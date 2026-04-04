import os
from dotenv import load_dotenv
from deepgram import (
    DeepgramClient,
    LiveTranscriptionEvents,
    LiveOptions,
    Microphone,
)

load_dotenv()

def main():
    try:
        deepgram = DeepgramClient(os.getenv("DEEPGRAM_API_KEY"))
        dg_connection = deepgram.listen.websocket.v("1")

        def on_message(self, result, **kwargs):
            sentence = result.channel.alternatives[0].transcript
            if len(sentence) > 0 and result.is_final:
                print(f"You said: {sentence}")

        def on_error(self, error, **kwargs):
            print(f"Deepgram Error: {error}")

        dg_connection.on(LiveTranscriptionEvents.Transcript, on_message)
        dg_connection.on(LiveTranscriptionEvents.Error, on_error)

        options = LiveOptions(
            model="nova-3",
            language="en-US",
            smart_format=True,
            encoding="linear16",
            channels=1,
            sample_rate=16000,
        )

        print("Connecting to Deepgram...")
        dg_connection.start(options)

        microphone = Microphone(dg_connection.send)
        microphone.start()

        print("🟢 MIC IS LIVE! Start speaking... (Press Enter to stop)")
        input("")

        microphone.finish()
        dg_connection.finish()
        print("🔴 Mic closed.")

    except Exception as e:
        print(f"Could not open mic: {e}")

if __name__ == "__main__":
    main()