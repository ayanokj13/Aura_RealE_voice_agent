import os
import json
import time
import queue
import threading
import requests
import pygame
import wave
import uuid
import argparse
import re
from datetime import datetime
from dotenv import load_dotenv
from groq import Groq
from deepgram import DeepgramClient, LiveTranscriptionEvents, LiveOptions, Microphone

import db_client

load_dotenv()

# ─────────────────────────────────────────────
# 1. PARSE INCOMING CALLER ID & INITIALIZE DB
# ─────────────────────────────────────────────
parser = argparse.ArgumentParser()
parser.add_argument("--phone", type=str, default="UNKNOWN", help="Incoming caller phone number")
args = parser.parse_args()

caller_phone = args.phone.strip()
print(f"\n[Telephony] Incoming connection from: '{caller_phone}'...")

lead_context, is_new_lead = db_client.initialize_caller(caller_phone)
lead_id = lead_context["id"] if lead_context else None

# ─────────────────────────────────────────────
# 2. INITIALIZE CLIENTS & SESSION
# ─────────────────────────────────────────────
groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))
deepgram = DeepgramClient(os.getenv("DEEPGRAM_API_KEY"))

session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
log_dir = f"logs/session_{session_id}"
os.makedirs(log_dir, exist_ok=True)

pygame.mixer.init()

is_aura_speaking = False
interrupt_event = threading.Event() 
buffer_lock = threading.Lock()
input_queue = queue.Queue()
transcript_buffer = ""

call_active = True 
BARGE_IN_MIN_CHARS = 25  
last_property_context = None
telegram_sent = False

transcript_file = os.path.join(log_dir, "transcript.txt")
audio_output_path = os.path.join(log_dir, "call_recording.wav")

def log_transcript(speaker, text):
    with open(transcript_file, "a") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {speaker}: {text}\n")

# ─────────────────────────────────────────────
# 3. DYNAMIC SYSTEM PROMPT & TOOLS
# ─────────────────────────────────────────────
if is_new_lead:
    crm_instructions = "This is a NEW caller. You have already greeted them. Ask for their name if you don't have it."
else:
    known_name = lead_context.get('name', 'there')
    crm_instructions = f"This is a RETURNING caller named {known_name}. You have already greeted them by name."

chat_history = [
    {
        "role": "system",
        "content": (
            "You are Aura, a conversational real estate AI for Haztech. "
            f"CONTEXT: {crm_instructions} "
            "Keep responses strictly under 2 short sentences. Be natural and conversational. "
            "Use the provided tools to search for properties or update the CRM when the user gives you information."
        )
    }
]

tools = [
    {
        "type": "function",
        "function": {
            "name": "get_property",
            "description": "Search the database for available properties.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {"type": "string", "description": "The city (e.g., Delhi, Mumbai)."},
                    "budget": {"type": "string", "description": "The spoken budget (e.g. '1 crore', '50 lakhs')."}
                },
                "required": ["location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_lead_profile",
            "description": "Update the CRM when the user provides their name, budget, timeline, or property preference.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "budget": {"type": "string", "description": "The spoken budget (e.g. '1 crore', '50 lakhs')."},
                    "urgency": {"type": "string", "enum": ["low", "medium", "high", "immediate"]},
                    "property_type": {"type": "string", "enum": ["plot", "villa", "flat"]}
                }
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "handoff_agent",
            # THE FIX: Removed parameters so the AI doesn't hallucinate trying to summarize crazy inputs
            "description": "Trigger this when the user explicitly asks to speak to a human, acts distressed, or asks complex legal questions.",
            "parameters": {
                "type": "object",
                "properties": {}
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "end_call",
            "description": "Trigger this when the user asks you to send details to their phone or hang up.",
            "parameters": {
                "type": "object",
                "properties": {}
            },
        },
    }
]

# ─────────────────────────────────────────────
# 4. TOOL FUNCTIONS
# ─────────────────────────────────────────────
def get_property(location, budget=None, **kwargs):
    global last_property_context
    print(f"\n[System: Searching DB for '{location}' | Budget: {budget}]...")
    data = db_client.search_properties(location, budget)
    if data:
        last_property_context = data
        return json.dumps(data)
    return json.dumps({"message": "No matches found."})

def update_lead_profile(name=None, budget=None, urgency=None, property_type=None):
    global lead_id
    print(f"\n[System: CRM Update 🎯 -> Name: {name} | Budget: {budget} | Urgency: {urgency} | Type: {property_type}]")
    if lead_id:
        db_client.update_lead_crm(lead_id, name=name, budget=budget, urgency=urgency, property_type=property_type)
    return json.dumps({"status": "success", "message": "Lead profile updated in CRM."})

def handoff_agent(**kwargs):
    global call_active
    print(f"\n[System: 🚨 ESCALATING TO HUMAN 🚨 -> Call transferred by AI]")
    call_active = False 
    return json.dumps({"status": "success", "message": "Agent notified. Say a polite goodbye and end."})

def end_call(**kwargs):
    global call_active
    print(f"\n[System: 📞 User requested details/wrap-up. Ending call...]")
    call_active = False 
    return json.dumps({"status": "success", "message": "Call ending. Say a polite goodbye."})

def send_telegram_message(text_content):
    global telegram_sent
    print(f"\n[System: Sending Telegram Message...] 📱")
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        requests.post(url, json={"chat_id": chat_id, "text": text_content})
        telegram_sent = True 
        return json.dumps({"status": "success"})
    except Exception as e:
        print(f"Telegram Error: {e}")
        return json.dumps({"error": str(e)})

# ─────────────────────────────────────────────
# 5. TEXT-TO-SPEECH WITH RECORDING
# ─────────────────────────────────────────────
def speak(text_to_say):
    global is_aura_speaking, transcript_buffer
    is_aura_speaking = True
    interrupt_event.clear()
    
    clean_text = re.sub(r'<.*?>', '', text_to_say).strip()
    if not clean_text:
        is_aura_speaking = False
        return
        
    log_transcript("Aura", clean_text)

    url = "https://api.deepgram.com/v1/speak?model=aura-asteria-en"
    headers = {"Authorization": f"Token {os.getenv('DEEPGRAM_API_KEY')}", "Content-Type": "application/json"}

    try:
        response = requests.post(url, headers=headers, json={"text": clean_text}, timeout=5)
        if response.status_code == 200:
            unique_filename = f"response_{uuid.uuid4().hex[:6]}.mp3"
            output_file = os.path.join(log_dir, unique_filename)
            
            with open(output_file, "wb") as f:
                f.write(response.content)

            pygame.mixer.music.load(output_file)
            pygame.mixer.music.play()

            while pygame.mixer.music.get_busy():
                if interrupt_event.is_set():
                    pygame.mixer.music.stop()
                    try: pygame.mixer.music.unload() 
                    except: pass 
                    print("\n⚡ [Aura Interrupted]")
                    break
                time.sleep(0.05)

            try:
                pygame.mixer.music.unload()
                if os.path.exists(output_file): os.remove(output_file)
            except: pass
    except Exception as e:
        print(f"TTS Error: {e}")

    is_aura_speaking = False
    with buffer_lock:
        captured = transcript_buffer.strip()
        if captured:
            transcript_buffer = ""
            if call_active:
                input_queue.put(captured)

# ─────────────────────────────────────────────
# 6. AI ORCHESTRATOR
# ─────────────────────────────────────────────
def process_user_input(user_input):
    global chat_history
    print(f"\nYou: {user_input}")
    log_transcript("User", user_input)
    chat_history.append({"role": "user", "content": user_input})

    try:
        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile", 
            messages=chat_history, 
            tools=tools, 
            tool_choice="auto"
        )
        msg = response.choices[0].message
        
        if msg.tool_calls:
            chat_history.append(msg)
            for tool_call in msg.tool_calls:
                args_str = tool_call.function.arguments
                args = json.loads(args_str) if args_str else {}
                if args is None:
                    args = {}
                
                name = tool_call.function.name
                
                if name == "get_property": res = get_property(**args)
                elif name == "update_lead_profile": res = update_lead_profile(**args)
                elif name == "handoff_agent": res = handoff_agent(**args)
                elif name == "end_call": res = end_call(**args)
                else: res = json.dumps({"error": "Unknown tool"})
                    
                chat_history.append({"tool_call_id": tool_call.id, "role": "tool", "name": name, "content": res})

            final_res = groq_client.chat.completions.create(model="llama-3.3-70b-versatile", messages=chat_history)
            ai_text = final_res.choices[0].message.content
        else:
            ai_text = msg.content

        if ai_text:
            print(f"Aura: {ai_text}")
            chat_history.append({"role": "assistant", "content": ai_text})
            speak(ai_text)
            
    except Exception as e:
        print(f"AI Logic Error: {e}")

# ─────────────────────────────────────────────
# 7. WORKER & MAIN
# ─────────────────────────────────────────────
def worker_loop():
    while True:
        user_text = input_queue.get()
        if user_text is None: 
            input_queue.task_done()
            break
        process_user_input(user_text)
        input_queue.task_done()

def main():
    global transcript_buffer, call_active, last_property_context, telegram_sent, chat_history
    threading.Thread(target=worker_loop, daemon=True).start()

    dg_connection = None
    microphone = None
    wav_file = wave.open(audio_output_path, 'wb')
    wav_file.setnchannels(1)
    wav_file.setsampwidth(2) 
    wav_file.setframerate(16000)

    try:
        dg_connection = deepgram.listen.websocket.v("1")

        def on_message(self, result, **kwargs):
            if not call_active: return 
            
            global transcript_buffer
            sentence = result.channel.alternatives[0].transcript
            
            if len(sentence) > 0 and result.is_final:
                with buffer_lock:
                    transcript_buffer += sentence + " "
                    current_len = len(transcript_buffer.strip())
                if is_aura_speaking and not interrupt_event.is_set():
                    if current_len >= BARGE_IN_MIN_CHARS:
                        interrupt_event.set()

            if result.speech_final and not is_aura_speaking:
                with buffer_lock:
                    user_text = transcript_buffer.strip()
                    if user_text:
                        transcript_buffer = ""
                        input_queue.put(user_text)

        def on_utterance_end(self, utterance_end, **kwargs):
            if not call_active: return
            global transcript_buffer
            if not is_aura_speaking:
                with buffer_lock:
                    user_text = transcript_buffer.strip()
                    if user_text:
                        transcript_buffer = ""
                        input_queue.put(user_text)

        def on_data(self, data, **kwargs):
            wav_file.writeframes(data)

        dg_connection.on(LiveTranscriptionEvents.Transcript, on_message)
        dg_connection.on(LiveTranscriptionEvents.UtteranceEnd, on_utterance_end)

        options = LiveOptions(
            model="nova-3", 
            language="en-IN", 
            smart_format=True, 
            encoding="linear16", 
            channels=1, 
            sample_rate=16000, 
            interim_results=True,          
            vad_events=True,               
            utterance_end_ms="1000",       
            endpointing=800                
        )
        dg_connection.start(options)
        
        def recording_sender(data):
            wav_file.writeframes(data)
            dg_connection.send(data)

        microphone = Microphone(recording_sender)
        microphone.start()

        print("\n🟢 AURA IS LIVE!")
        
        if is_new_lead:
            greeting = "Hi, thanks for calling Hex real estate. I'm Aura. Who am I speaking with today?"
        else:
            known_name = lead_context.get('name', 'there')
            greeting = f"Hi {known_name}, welcome back to Hex real estate! Are you still looking for a property today?"
            
        print(f"Aura: {greeting}")
        chat_history.append({"role": "assistant", "content": greeting})
        speak(greeting)
            
        while call_active: 
            time.sleep(0.1)
            
        print("\n[System: 📞 Call wrapping up. Waiting for Aura to finish her final words...]")
        input_queue.join()

    except KeyboardInterrupt:
        print("\n🔴 Shutting down...")
    finally:
        if last_property_context and not telegram_sent:
            print("\n[System: 🚨 Call ended. Intercepting to send property details to Telegram...]")
            msg_text = "🏠 *Property Details Summary:*\n\n"
            for prop in last_property_context[:2]:
                for key, value in prop.items():
                    if key not in ["id", "created_at", "deleted_at"]: 
                        msg_text += f"• *{key.capitalize()}*: {value}\n"
                msg_text += "\n"
            send_telegram_message(msg_text)

        input_queue.put(None)
        if microphone: microphone.finish()
        if dg_connection: dg_connection.finish()
        wav_file.close()
        pygame.mixer.quit()
        print(f"✅ Gracefully terminated. Logs in {log_dir}")

if __name__ == "__main__":
    main()