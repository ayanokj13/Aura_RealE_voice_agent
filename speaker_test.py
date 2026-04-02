import os
import requests
import pygame
from dotenv import load_dotenv

load_dotenv()

def speak(text_to_say):
    print(f"Generating audio for: '{text_to_say}'...")
    
    DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")
    # Using Deepgram's 'Asteria' voice (a highly realistic, polite female voice)
    # Other options: aura-callisto-en (male), aura-stella-en (female)
    url = "https://api.deepgram.com/v1/speak?model=aura-asteria-en"
    
    headers = {
        "Authorization": f"Token {DEEPGRAM_API_KEY}",
        "Content-Type": "application/json"
    }
    
    payload = {
        "text": text_to_say
    }
    
    # Make the request to Deepgram
    response = requests.post(url, headers=headers, json=payload)
    
    if response.status_code == 200:
        output_file = "response.mp3"
        
        # Save the audio file
        with open(output_file, "wb") as f:
            f.write(response.content)
            
        print("🔊 Playing audio...")
        
        # Play the audio using Pygame
        pygame.mixer.init()
        pygame.mixer.music.load(output_file)
        pygame.mixer.music.play()
        
        # Keep script running while audio plays
        while pygame.mixer.music.get_busy():
            pygame.time.Clock().tick(10)
            
        # Clean up
        pygame.mixer.quit()
        if os.path.exists(output_file):
            os.remove(output_file)
            
        print("✅ Finished speaking.")
    else:
        print(f"Deepgram TTS Error: {response.status_code} - {response.text}")

if __name__ == "__main__":
    test_phrase = "Hello! I am Aura. My enterprise-grade voice system is now fully operational."
    speak(test_phrase)