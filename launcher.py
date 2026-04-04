import subprocess
import sys  
from flask import Flask, request, render_template_string
import webbrowser
import threading
import time

app = Flask(__name__)

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Haztech Call Simulator</title>
    <style>
        body { font-family: Arial, sans-serif; display: flex; justify-content: center; align-items: center; height: 100vh; background-color: #f4f4f9; }
        .card { background: white; padding: 30px; border-radius: 10px; box-shadow: 0 4px 8px rgba(0,0,0,0.1); text-align: center; }
        input { padding: 10px; font-size: 16px; margin: 10px 0; width: 80%; border: 1px solid #ccc; border-radius: 5px; }
        button { background-color: #4CAF50; color: white; border: none; padding: 10px 20px; font-size: 16px; border-radius: 5px; cursor: pointer; }
        button:hover { background-color: #45a049; }
    </style>
</head>
<body>
    <div class="card">
        <h2>📞 Incoming Call Simulator</h2>
        <p>Enter the caller's phone number to trigger Aura.</p>
        <form method="POST" action="/call">
            <input type="text" name="phone_number" placeholder="e.g., 9876543210" required>
            <br>
            <button type="submit">Simulate Call</button>
        </form>
    </div>
</body>
</html>
"""

@app.route('/')
def home():
    return render_template_string(HTML_TEMPLATE)

@app.route('/call', methods=['POST'])
def start_call():
    phone_number = request.form['phone_number']
    print(f"\n🚀 [Telephony Server] Routing call from {phone_number} to Aura...")
    
    # FIX: Use sys.executable instead of the hardcoded "python" string
    subprocess.Popen([sys.executable, "aura.py", "--phone", phone_number])
    
    return f"<h3>✅ Call initiated for {phone_number}! Please check your terminal to speak to Aura.</h3> <a href='/'>Go Back</a>"

if __name__ == '__main__':
    # Open the browser automatically to the new port
    threading.Timer(1.25, lambda: webbrowser.open("http://127.0.0.1:5001")).start()
    # Run the server on port 5001 to avoid Windows permission errors
    app.run(port=5001)