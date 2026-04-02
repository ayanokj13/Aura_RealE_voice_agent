import os
from dotenv import load_dotenv
from supabase import create_client, Client

# Load environment variables
load_dotenv()

url: str = os.environ.get("SUPABASE_URL")
key: str = os.environ.get("SUPABASE_KEY")

if not url or not key:
    raise ValueError("Supabase credentials not found in .env file")

supabase: Client = create_client(url, key)

def query_properties_by_location(location_keyword: str):
    """Fetches properties from Supabase based on location."""
    print(f"Searching database for properties in: {location_keyword}...")
    
    # Using 'ilike' for case-insensitive partial matching
    response = supabase.table("properties").select("*").ilike("location", f"%{location_keyword}%").execute()
    
    data = response.data
    if data:
        print(f"Found {len(data)} property/properties:")
        for prop in data:
            print(f"\n- {prop['name']} ({prop['bhk']} BHK)")
            print(f"  Price: {prop['price']}")
            print(f"  Amenities: {prop['amenities']}")
            print(f"  Status: {prop['availability_status']}")
        return data
    else:
        print("No properties found in that location.")
        return None

if __name__ == "__main__":
    # Test the query
    test_location = "Munnar"
    query_properties_by_location(test_location)