import os
import json
from dotenv import load_dotenv
from groq import Groq

# NEW: Import our Decoupled Database Client instead of raw Supabase
import db_client

load_dotenv()

# Initialize Clients
groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))

# 1. Define the Tool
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
                    },
                    "budget": {
                        "type": "string",
                        "description": "The maximum budget the user has."
                    }
                },
                "required": ["location"],
            },
        },
    }
]

# 2. The Database Fetch Function (Now cleanly delegated!)
def get_property(location, budget=None):
    print(f"\n[System: AI is searching database via db_client for '{location}']...")
    
    # We call our new isolated database file
    db_data = db_client.search_properties(location, budget_max=budget)
    
    if db_data:
        return json.dumps(db_data)
    else:
        return json.dumps({"message": "No properties found matching that criteria."})

# 3. The Main AI Loop
def ask_aura(user_input):
    print(f"\nYou asked: {user_input}")
    
    messages = [
        {
            "role": "system",
            "content": "You are Aura, a polite real estate assistant. ALWAYS use the get_property tool to search the database. Keep your final answers strictly under 2 sentences."
        },
        {
            "role": "user",
            "content": user_input
        }
    ]

    response = groq_client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=messages,
        tools=tools,
        tool_choice="auto",
        max_tokens=1024
    )

    response_message = response.choices[0].message
    tool_calls = response_message.tool_calls

    if tool_calls:
        messages.append(response_message)
        
        for tool_call in tool_calls:
            function_name = tool_call.function.name
            function_args = json.loads(tool_call.function.arguments)
            
            if function_name == "get_property":
                # Safely pass arguments to our new function
                db_result = get_property(
                    location=function_args.get("location"),
                    budget=function_args.get("budget")
                )
                
                messages.append(
                    {
                        "tool_call_id": tool_call.id,
                        "role": "tool",
                        "name": function_name,
                        "content": db_result,
                    }
                )
                
        final_response = groq_client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=messages
        )
        
        print(f"\nAura: {final_response.choices[0].message.content}\n")
    else:
        print(f"\nAura: {response_message.content}\n")

if __name__ == "__main__":
    # Test Case 1: Simple Location
    ask_aura("Hi, I am looking for a property in Anjuna.")
    
    # Test Case 2: Location + Budget Constraints
    ask_aura("I need a plot in Assagao, my budget is 1.5 Crores.")