from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import HTMLResponse
import uvicorn

app = FastAPI(title="Project Aura MVP")

@app.post("/incoming-call")
async def handle_incoming_call(request: Request):
    """
    Twilio hits this endpoint when someone calls the number.
    We return XML telling Twilio to open a WebSocket to our server.
    """
    # Using your exact ngrok URL (converted to wss:// for websockets)
    ngrok_domain = "antonomastically-metachronal-kymani.ngrok-free.dev"
    
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <Response>
        <Say>Hello, this is Aura. Connection established.</Say>
        <Connect>
            <Stream url="wss://{ngrok_domain}/media-stream" />
        </Connect>
    </Response>
    """
    return HTMLResponse(content=twiml, media_type="text/xml")

@app.websocket("/media-stream")
async def websocket_endpoint(websocket: WebSocket):
    """
    This is where the live audio stream arrives.
    """
    await websocket.accept()
    print("🟢 WEBSOCKET CONNECTED: Call is live!")
    
    try:
        while True:
            # Twilio sends JSON data containing base64 audio
            data = await websocket.receive_text()
            # Printing a tiny slice of it so it doesn't flood your screen
            print(f"Streaming data chunk: {data[:60]}...") 
            
    except WebSocketDisconnect:
        print("🔴 WEBSOCKET DISCONNECTED: Call ended.")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)