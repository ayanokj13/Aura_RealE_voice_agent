import os
import json
import re
from supabase import create_client, Client
from dotenv import load_dotenv

load_dotenv()

supabase: Client = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY"))

def parse_indian_budget(budget_str):
    """Converts spoken text like '1.5 crores' into 15000000."""
    if not budget_str: return None
    b = str(budget_str).lower().replace(',', '')
    
    # Extract the first number found in the string
    numbers = re.findall(r'\d+\.?\d*', b)
    if not numbers: return None
    
    val = float(numbers[0])
    
    if "cr" in b or "crore" in b: 
        return int(val * 10000000)
    if "lakh" in b or "lac" in b: 
        return int(val * 100000)
    
    return int(val)

def initialize_caller(phone_number):
    try:
        response = supabase.table("leads").select("*").eq("phone", phone_number).is_("deleted_at", "null").execute()
        
        if response.data:
            lead = response.data[0]
            supabase.table("leads").update({"last_contacted_at": "now()"}).eq("id", lead["id"]).execute()
            print(f"[DB] Existing Lead Found: {lead['name']}")
            return lead, False
        else:
            new_lead = {
                "name": "Unknown Caller",
                "phone": phone_number,
                "source": "call",
                "status": "new",
                "assigned_agent_id": 3
            }
            insert_response = supabase.table("leads").insert(new_lead).execute()
            print(f"[DB] New Lead Created for Phone: {phone_number}")
            return insert_response.data[0], True
            
    except Exception as e:
        print(f"[DB Error - initialize_caller]: {e}")
        return None, True

def search_properties(location, budget=None):
    try:
        query = supabase.table("properties").select("*").eq("status", "available").is_("deleted_at", "null")
        if location:
            query = query.ilike("location", f"%{location}%")
            
        # Parse the string budget into a real number!
        parsed_budget = parse_indian_budget(budget)
        if parsed_budget:
            query = query.lte("price", parsed_budget)
            
        response = query.execute()
        return response.data if response.data else []
    except Exception as e:
        print(f"[DB Error - search_properties]: {e}")
        return []

def update_lead_crm(lead_id, name=None, budget=None, urgency=None, property_type=None):
    try:
        update_data = {}
        if name and name.lower() not in ["none", "unknown caller"]: 
            update_data["name"] = name
            
        # Parse the string budget into a real number before saving to CRM!
        parsed_budget = parse_indian_budget(budget)
        if parsed_budget: 
            update_data["budget_max"] = parsed_budget
            
        if urgency: 
            update_data["urgency"] = urgency
        if property_type: 
            update_data["preferred_property_type"] = property_type
        
        if update_data:
            supabase.table("leads").update(update_data).eq("id", lead_id).execute()
            print(f"[DB] Successfully updated CRM payload: {update_data}")
        return True
    except Exception as e:
        print(f"[DB Error - update_lead_crm]: {e}")
        return False