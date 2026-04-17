import os
import json
import time
import re
import base64
import asyncio
from datetime import datetime
from dotenv import load_dotenv

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
import uvicorn
import httpx

from groq import AsyncGroq
from deepgram import DeepgramClient, LiveTranscriptionEvents, LiveOptions

import db_client

load_dotenv()

app = FastAPI()
groq_client = AsyncGroq(api_key=os.getenv("GROQ_API_KEY"))
deepgram = DeepgramClient(os.getenv("DEEPGRAM_API_KEY"))

BARGE_IN_MIN_CHARS = 25
SESSION_DIR = "logs"
os.makedirs(SESSION_DIR, exist_ok=True)

# The static tool definitions
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_property",
            "description": "Search the database for available properties.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {"type": "string", "description": "The city (e.g., Delhi, Mumbai, Pune)."},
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
            "description": "Trigger this when the user explicitly asks to speak to a human or acts distressed.",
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

@app.websocket("/media")
async def media_stream(websocket: WebSocket, phone: str = "UNKNOWN"):
    await websocket.accept()
    caller_phone = phone.strip()
    print(f"\n📞 [Telephony] Incoming connection from: '{caller_phone}'...")

    # --- 1. ISOLATED PER-CALL STATE ---
    # Everything defined here belongs ONLY to this specific phone call
    lead_context, is_new_lead = await asyncio.to_thread(db_client.initialize_caller, caller_phone)
    lead_id = lead_context["id"] if lead_context else None

    if is_new_lead:
        crm_instructions = "This is a NEW caller. You have already greeted them. Ask for their name if you don't have it."
    else:
        known_name = lead_context.get('name', 'there')
        crm_instructions = f"This is a RETURNING caller named {known_name}. You have already greeted them by name."

    chat_history = [
        {
            "role": "system",
            "content": (
                "You are Aura, a polite and professional real estate assistant for Haztech. "
                f"CONTEXT: {crm_instructions} "
                "Keep your responses very brief, natural, and conversational (maximum 2 sentences). "
                "IMPORTANT: Always use the native tool API. NEVER write raw tool calls or <function> tags in your text output."
            )
        }
    ]

    transcript_buffer = ""
    last_user_text = ""
    last_user_time = 0
    is_aura_speaking = False
    interrupt_event = asyncio.Event()
    last_property_context = None
    call_active = True

    # Call Logging
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    transcript_file = os.path.join(SESSION_DIR, f"transcript_{caller_phone}_{session_id}.txt")

    def log_transcript(speaker, text):
        with open(transcript_file, "a") as f:
            f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {speaker}: {text}\n")

    # --- 2. LOCAL TOOL FUNCTIONS ---
    def get_property(location, budget=None, **kwargs):
        nonlocal last_property_context
        print(f"\n[System: Searching DB for '{location}' | Budget: {budget}]...")
        data = db_client.search_properties(lead_id, location, budget)
        if data:
            last_property_context = data
            return json.dumps(data)
        return json.dumps({"message": "No matches found."})

    def update_lead_profile(name=None, budget=None, urgency=None, property_type=None):
        print(f"\n[System: CRM Update 🎯 -> Name: {name} | Budget: {budget} | Urgency: {urgency} | Type: {property_type}]")
        if lead_id:
            db_client.update_lead_crm(lead_id, name=name, budget=budget, urgency=urgency, property_type=property_type)
        return json.dumps({"status": "success", "message": "Lead profile updated in CRM."})

    def handoff_agent(**kwargs):
        nonlocal call_active
        print(f"\n[System: 🚨 ESCALATING TO HUMAN 🚨 -> Call transferred by AI]")
        call_active = False 
        return json.dumps({"status": "success", "message": "Agent notified. Say a polite goodbye and end."})

    def end_call(**kwargs):
        nonlocal call_active
        print(f"\n[System: 📞 User requested details/wrap-up. Ending call...]")
        call_active = False 
        return json.dumps({"status": "success", "message": "Call ending. Say a polite goodbye."})

    # --- 3. ASYNC HELPER FUNCTIONS ---
    async def send_audio_to_twilio(audio_bytes):
        payload = base64.b64encode(audio_bytes).decode("utf-8")
        try:
            await websocket.send_text(json.dumps({
                "event": "media",
                "media": {"payload": payload}
            }))
        except Exception:
            pass # Socket might be closed

    async def clear_twilio_buffer():
        try:
            await websocket.send_text(json.dumps({"event": "clear"}))
        except Exception:
            pass

    async def speak(text_to_say):
        nonlocal is_aura_speaking, transcript_buffer
        is_aura_speaking = True
        interrupt_event.clear()

        # STRENGTHENED SCRUBBER: Catches stray brackets and JSON artifacts
        clean_text = re.sub(r'\{.*?\}', '', text_to_say, flags=re.DOTALL)
        clean_text = re.sub(r'<.*?>', '', clean_text, flags=re.DOTALL)
        clean_text = clean_text.replace('{', '').replace('}', '').strip()

        if not clean_text or len(clean_text) < 2:
            is_aura_speaking = False
            return

        print(f"Aura: {clean_text}")
        await asyncio.to_thread(log_transcript, "Aura", clean_text)

        url = "https://api.deepgram.com/v1/speak?model=aura-asteria-en&encoding=linear16&sample_rate=16000"
        headers = {"Authorization": f"Token {os.getenv('DEEPGRAM_API_KEY')}"}

        try:
            async with httpx.AsyncClient() as client:
                async with client.stream("POST", url, headers=headers, json={"text": clean_text}, timeout=10.0) as response:
                    if response.status_code == 200:
                        async for chunk in response.aiter_bytes(chunk_size=4096):
                            if interrupt_event.is_set() or not call_active:
                                print("\n⚡ [Aura Interrupted]")
                                await clear_twilio_buffer()
                                break
                            if chunk:
                                await send_audio_to_twilio(chunk)
        except Exception as e:
            print(f"TTS Streaming Error: {e}")

        is_aura_speaking = False
        transcript_buffer = ""

    async def process_user_input(user_input):
        nonlocal chat_history, last_user_text, last_user_time

        user_input = user_input.strip()
        current_time = time.time()

        if (current_time - last_user_time) < 1.5 or user_input.lower() == last_user_text.lower():
            return

        last_user_text = user_input
        last_user_time = current_time

        print(f"\nYou: {user_input}")
        await asyncio.to_thread(log_transcript, "User", user_input)
        chat_history.append({"role": "user", "content": user_input})

        try:
            response = await groq_client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=chat_history,
                tools=tools,
                tool_choice="auto",
                parallel_tool_calls=False
            )
            msg = response.choices[0].message
            msg_dict = msg.model_dump(exclude_unset=True) if hasattr(msg, "model_dump") else dict(msg)

            if msg.tool_calls:
                chat_history.append(msg_dict)
                for tool_call in msg.tool_calls:
                    args_str = tool_call.function.arguments
                    args = json.loads(args_str) if args_str else {}
                    name = tool_call.function.name

                    if name == "get_property":
                        res = await asyncio.to_thread(get_property, **args)
                    elif name == "update_lead_profile":
                        res = await asyncio.to_thread(update_lead_profile, **args)
                    elif name == "handoff_agent":
                        res = await asyncio.to_thread(handoff_agent, **args)
                    elif name == "end_call":
                        res = await asyncio.to_thread(end_call, **args)
                    else:
                        res = json.dumps({"error": "Unknown tool"})

                    chat_history.append({"tool_call_id": tool_call.id, "role": "tool", "name": name, "content": res})

                final_res = await groq_client.chat.completions.create(model="llama-3.3-70b-versatile", messages=chat_history)
                ai_text = final_res.choices[0].message.content
            else:
                ai_text = msg.content

            if ai_text and call_active:
                await speak(ai_text)
                chat_history.append({"role": "assistant", "content": ai_text})

        except Exception as e:
            error_msg = str(e)
            print(f"AI Logic Error: {error_msg}")
            if "400" in error_msg or "invalid_request_error" in error_msg:
                fallback = "Let me pull up those details for you right now."
                chat_history.append({"role": "assistant", "content": fallback})
                await speak(fallback)

    # --- 4. DEEPGRAM STT WEBSOCKET CONNECTION ---
    dg_connection = deepgram.listen.asyncwebsocket.v("1")

    async def on_message(self, result, **kwargs):
        nonlocal transcript_buffer, is_aura_speaking
        sentence = result.channel.alternatives[0].transcript

        if len(sentence) > 0 and result.is_final:
            transcript_buffer += sentence + " "
            if is_aura_speaking and len(transcript_buffer.strip()) >= BARGE_IN_MIN_CHARS:
                interrupt_event.set()

        if result.speech_final and not is_aura_speaking:
            user_text = transcript_buffer.strip()
            if user_text:
                transcript_buffer = ""
                asyncio.create_task(process_user_input(user_text))

    async def on_utterance_end(self, utterance_end, **kwargs):
        nonlocal transcript_buffer, is_aura_speaking
        if not is_aura_speaking:
            user_text = transcript_buffer.strip()
            if user_text:
                transcript_buffer = ""
                asyncio.create_task(process_user_input(user_text))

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
    await dg_connection.start(options)

    # --- 5. START THE CALL ---
    if is_new_lead:
        greeting = "Hi, thanks for calling Haztech real estate. I'm Aura. Who am I speaking with today?"
    else:
        known_name = lead_context.get('name', 'there')
        greeting = f"Hi {known_name}, welcome back to Haztech real estate! Are you still looking for a property today?"

    chat_history.append({"role": "assistant", "content": greeting})
    asyncio.create_task(speak(greeting))

    # --- 6. THE TWILIO AUDIO LOOP ---
    try:
        while call_active:
            data = await websocket.receive_text()
            msg = json.loads(data)
            
            if msg['event'] == 'media':
                audio_bytes = base64.b64decode(msg['media']['payload'])
                await dg_connection.send(audio_bytes)
                
            elif msg['event'] == 'stop' or msg['event'] == 'closed':
                call_active = False
                break
                
    except WebSocketDisconnect:
        print(f"\n🔴 [Telephony] Call Disconnected by {caller_phone}.")
        call_active = False
        
    finally:
        # --- 7. POST-CALL TEARDOWN ---
        await dg_connection.finish()

        if lead_id and len(chat_history) > 2:
            print(f"\n[System: 📝 Generating call summary for {caller_phone} CRM...]")
            transcript = ""
            for m in chat_history:
                if m.get("role") in ["user", "assistant", "tool"] and m.get("content"):
                    clean = re.sub(r'<.*?>', '', str(m.get("content")), flags=re.DOTALL).strip()
                    if clean: transcript += f"{m.get('role').capitalize()}: {clean}\n"
            try:
                res = await groq_client.chat.completions.create(
                    model="llama-3.1-8b-instant",
                    messages=[{"role": "user", "content": "Summarize the following real estate call in 2 concise sentences: \n\n" + transcript}]
                )
                call_summary = res.choices[0].message.content.strip()
                print(f"[Summary Output]: {call_summary}")
                await asyncio.to_thread(db_client.log_call_and_update_lead, lead_id, call_summary)
            except Exception as e:
                print(f"Summary Generation Error: {e}")

        if last_property_context:
            print("\n[System: 🚨 Intercepting to send property details to Telegram...]")
            msg_text = "🏠 *Property Details Summary:*\n\n"
            for prop in last_property_context[:2]:
                for k, v in prop.items():
                    if k not in ["id", "created_at", "deleted_at"]:
                        msg_text += f"• *{k.capitalize()}*: {v}\n"
                msg_text += "\n"
            try:
                import requests
                url = f"https://api.telegram.org/bot{os.getenv('TELEGRAM_BOT_TOKEN')}/sendMessage"
                await asyncio.to_thread(requests.post, url, json={"chat_id": os.getenv("TELEGRAM_CHAT_ID"), "text": msg_text})
            except Exception as e:
                print(f"Telegram Error: {e}")

        print(f"✅ Teardown complete. AURA is ready for the next call.")

if __name__ == "__main__":
    print("\n🚀 Starting AURA Telephony Server on port 8000...")
    uvicorn.run(app, host="0.0.0.0", port=8000)