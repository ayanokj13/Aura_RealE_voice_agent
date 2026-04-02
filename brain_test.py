import os
import json
from dotenv import load_dotenv
from groq import Groq
from supabase import create_client, Client

load_dotenv()

# Initialize Clients
groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))
supabase: Client = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY"))

# 1. Define the Tool (This tells the LLM how and when to search the database)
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
                        "description": "The city or location to search for properties (e.g., Mumbai, Munnar, Goa)",
                    }
                },
                "required": ["location"],
            },
        },
    }
]

# 2. The Database Fetch Function
def get_property(location):
    print(f"\n[System: AI is searching database for '{location}']...")
    # Fetch from Supabase using case-insensitive partial match
    response = supabase.table("properties").select("*").ilike("location", f"%{location}%").execute()
    
    if response.data:
        return json.dumps(response.data)
    else:
        return json.dumps({"message": "No properties found in that location."})

# 3. The Main AI Loop
def ask_aura(user_input):
    print(f"\nYou asked: {user_input}")
    
    # The "God Prompt"
    messages = [
        {
            "role": "system",
            "content": "You are Aura, a polite and professional real estate assistant. When a user asks about homes, ALWAYS use the get_property tool to search the database. Do not make up properties. Keep your final answers conversational, natural to speak out loud, and strictly under 2 sentences."
        },
        {
            "role": "user",
            "content": user_input
        }
    ]

    # Step 1: Send the question to Groq
    response = groq_client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=messages,
        tools=tools,
        tool_choice="auto",
        max_tokens=1024
    )

    response_message = response.choices[0].message
    tool_calls = response_message.tool_calls

    # Step 2: Check if the AI decided it needs to use the database
    if tool_calls:
        messages.append(response_message) # Append the assistant's tool call request
        
        for tool_call in tool_calls:
            function_name = tool_call.function.name
            function_args = json.loads(tool_call.function.arguments)
            
            if function_name == "get_property":
                # Execute our Supabase function
                db_result = get_property(location=function_args.get("location"))
                
                # Step 3: Send the database results back to the AI
                messages.append(
                    {
                        "tool_call_id": tool_call.id,
                        "role": "tool",
                        "name": function_name,
                        "content": db_result,
                    }
                )
                
        # Get the final conversational response from the AI
        final_response = groq_client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=messages
        )
        
        print(f"\nAura: {final_response.choices[0].message.content}\n")
    else:
        # If no tool was needed (e.g., user just said "Hello")
        print(f"\nAura: {response_message.content}\n")

if __name__ == "__main__":
    # Test Case 1: Database Lookup
    ask_aura("Hi, I am looking for a property in Munnar. Do you have anything?")
    
    # Test Case 2: General Conversation
    ask_aura("Thanks for your help!")