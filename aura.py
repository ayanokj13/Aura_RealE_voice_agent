import os
import json
import time
import requests
import pygame
from dotenv import load_dotenv
from groq import Groq
from supabase import create_client, Client
from deepgram import DeepgramClient, LiveTranscriptionEvents, LiveOptions, Microphone

load_dotenv()

# --- 1. INITIALIZE CLIENTS ---
groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))
supabase: Client = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY"))
deepgram = DeepgramClient(os.getenv("DEEPGRAM_API_KEY"))

# --- 2. GLOBAL STATE & CONTEXT ---
is_aura_speaking = False
transcript_buffer = ""

# The AI's memory. We updated the prompt to tell her about her new texting ability!
chat_history = [
    {
        "role": "system",
        "content": "You are Aura, a polite real estate assistant. ALWAYS use the 'get_property' tool to search the database. If a user asks you to send them the details, or if the conversation is ending, ALWAYS use the 'send_message' tool to send a text summary of the properties to their phone. Keep your spoken answers under 2 sentences, but you can put lots of details in the text message."
    }
]

# We added the second tool: send_message
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_property",
            "description": "Get available real estate properties in a specific location.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "The city or location to search for properties.",
                    }
                },
                "required": ["location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_message",
            "description": "Send a detailed text message summary of properties to the user's phone.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text_content": {
                        "type": "string",
                        "description": "The detailed message to send to the user. Include property names, prices, and features.",
                    }
                },
                "required": ["text_content"],
            },
        },
    }
]

# --- 3. DATABASE & MESSAGING FUNCTIONS ---
def get_property(location):
    print(f"\n[System: Searching database for '{location}']...")
    response = supabase.table("properties").select("*").ilike("location", f"%{location}%").execute()
    if response.data:
        return json.dumps(response.data)
    return json.dumps({"message": "No properties found in that location."})

def send_telegram_message(text_content):
    print(f"\n[System: Sending Telegram Message to your phone...] 📱")
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    
    payload = {"chat_id": chat_id, "text": text_content}
    try:
        response = requests.post(url, json=payload)
        if response.status_code == 200:
            return json.dumps({"status": "success", "message": "Message successfully delivered to user."})
        else:
            return json.dumps({"status": "error", "message": "Failed to deliver message."})
    except Exception as e:
        return json.dumps({"status": "error", "message": str(e)})

# --- 4. TEXT TO SPEECH FUNCTION ---
def speak(text_to_say):
    global is_aura_speaking
    is_aura_speaking = True 
    
    url = "https://api.deepgram.com/v1/speak?model=aura-asteria-en"
    headers = {
        "Authorization": f"Token {os.getenv('DEEPGRAM_API_KEY')}",
        "Content-Type": "application/json"
    }
    
    response = requests.post(url, headers=headers, json={"text": text_to_say})
    
    if response.status_code == 200:
        output_file = "response.mp3"
        with open(output_file, "wb") as f:
            f.write(response.content)
            
        pygame.mixer.init()
        pygame.mixer.music.load(output_file)
        pygame.mixer.music.play()
        
        while pygame.mixer.music.get_busy():
            pygame.time.Clock().tick(10)
            
        pygame.mixer.quit()
        if os.path.exists(output_file):
            os.remove(output_file)
            
    is_aura_speaking = False 

# --- 5. THE AI BRAIN ---
def process_user_input(user_input):
    global chat_history
    print(f"\nYou: {user_input}")
    
    chat_history.append({"role": "user", "content": user_input})
    
    response = groq_client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=chat_history,
        tools=tools,
        tool_choice="auto",
        max_tokens=1024
    )
    
    response_message = response.choices[0].message
    tool_calls = response_message.tool_calls

    if tool_calls:
        chat_history.append(response_message)
        for tool_call in tool_calls:
            function_args = json.loads(tool_call.function.arguments)
            function_name = tool_call.function.name
            
            # The Brain now decides WHICH tool to use!
            if function_name == "get_property":
                tool_result = get_property(location=function_args.get("location"))
            elif function_name == "send_message":
                tool_result = send_telegram_message(text_content=function_args.get("text_content"))
            
            chat_history.append({
                "tool_call_id": tool_call.id,
                "role": "tool",
                "name": function_name,
                "content": tool_result,
            })
            
        final_response = groq_client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=chat_history
        )
        ai_text = final_response.choices[0].message.content
    else:
        ai_text = response_message.content

    print(f"Aura: {ai_text}")
    chat_history.append({"role": "assistant", "content": ai_text})
    speak(ai_text)

# --- 6. THE MAIN LOOP (MICROPHONE) ---
def main():
    global is_aura_speaking, transcript_buffer
    dg_connection = None
    microphone = None
    
    try:
        dg_connection = deepgram.listen.websocket.v("1")

        def on_message(self, result, **kwargs):
            global is_aura_speaking, transcript_buffer
            
            if is_aura_speaking:
                return
                
            sentence = result.channel.alternatives[0].transcript
            
            if len(sentence) > 0 and result.is_final:
                transcript_buffer += sentence + " "
                
            if result.speech_final and len(transcript_buffer.strip()) > 0:
                user_text = transcript_buffer.strip()
                transcript_buffer = "" 
                process_user_input(user_text)

        dg_connection.on(LiveTranscriptionEvents.Transcript, on_message)

        options = LiveOptions(
            model="nova-3",
            language="en-US",
            smart_format=True,
            encoding="linear16",
            channels=1,
            sample_rate=16000,
            endpointing=500 
        )

        dg_connection.start(options)
        microphone = Microphone(dg_connection.send)
        microphone.start()

        print("\n🟢 AURA IS LIVE! Go ahead and speak. (Press Ctrl+C to stop)")
        
        while True:
            time.sleep(0.1)

    except KeyboardInterrupt:
        print("\n🔴 Shutting down Aura...")
    except Exception as e:
        print(f"Error: {e}")
    finally:
        print("Cleaning up audio hardware...")
        if microphone is not None:
            microphone.finish()
        if dg_connection is not None:
            dg_connection.finish()
        print("✅ Gracefully terminated.")

if __name__ == "__main__":
    main()