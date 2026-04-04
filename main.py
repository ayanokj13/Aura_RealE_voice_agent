from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import HTMLResponse
import uvicorn

app = FastAPI(title="Project Aura MVP")

@app.post("/incoming-call")
async def handle_incoming_call(request: Request):
    """
    Twilio hits this endpoint when someone calls the number.
    In Phase 3, this function will extract the caller's phone number 
    from the Twilio request payload and initialize our db_client logic.
    """
    # Replace with your active ngrok URL
    ngrok_domain = "antonomastically-metachronal-kymani.ngrok-free.dev"
    
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <Response>
        <Say>Hello, this is Haztech. Transferring you to Aura.</Say>
        <Connect>
            <Stream url="wss://{ngrok_domain}/media-stream" />
        </Connect>
    </Response>
    """
    return HTMLResponse(content=twiml, media_type="text/xml")

@app.websocket("/media-stream")
async def websocket_endpoint(websocket: WebSocket):
    """
    This is where the live audio stream arrives from Twilio.
    In Phase 3, we will pipe this audio directly into Deepgram Nova-3.
    """
    await websocket.accept()
    print("🟢 WEBSOCKET CONNECTED: Call is live!")
    
    try:
        while True:
            # Twilio sends JSON data containing base64 audio payload
            data = await websocket.receive_text()
            print(f"Streaming data chunk: {data[:60]}...")
            
    except WebSocketDisconnect:
        print("🔴 WEBSOCKET DISCONNECTED: Call ended.")

if __name__ == "__main__":
    print("Note: For local testing with your computer's mic, run `python launcher.py` instead.")
    uvicorn.run(app, host="0.0.0.0", port=8000)