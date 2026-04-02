# Project Aura: Voice AI Agent

This repository contains the MVP for Project Aura, a real-time conversational real estate AI agent. It utilizes a local hardware bridge for audio I/O, Supabase for data retrieval, Groq (Llama 3.1) for logic, and Telegram for post-call handoffs.

## Developer Setup Guide

Follow these 5 steps to run the agent locally.

### Step 1: Clone the Repository

Clone this repository to your local machine and navigate into the project directory:
`git clone [your-repo-link]`
`cd [your-repo-name]`

### Step 2: Initialize Virtual Environment

Create and activate a clean Python virtual environment to isolate dependencies:
`python -m venv venv`

- Windows: `venv\Scripts\activate`
- Mac/Linux: `source venv/bin/activate`

### Step 3: Install Dependencies

Install the required packages. Note: The Deepgram SDK is strictly pinned to v3.9.0 in the requirements file to ensure module compatibility. Do not upgrade this package.
`pip install -r requirements.txt`

### Step 4: Configure Environment Variables

Create a new file named `.env` in the root directory. Request the development API keys from the project lead and populate the following variables:
`SUPABASE_URL=your_supabase_url`
`SUPABASE_KEY=your_supabase_anon_key`
`DEEPGRAM_API_KEY=your_deepgram_key`
`GROQ_API_KEY=your_groq_key`
`TELEGRAM_BOT_TOKEN=your_telegram_bot_token`
`TELEGRAM_CHAT_ID=your_personal_chat_id`

### Step 5: Run the Master Script

Ensure your microphone and speakers are unmuted. Execute the main application loop:
`python aura.py`
Wait for the terminal to display "AURA IS LIVE" before speaking. Press `Ctrl+C` to gracefully terminate the audio hardware threads.
