from flask import Flask, render_template, request, jsonify
from supabase import create_client, Client
from google import genai  
from google.genai import types # For strict JSON formatting with Gemini
import os
import random # For Short IDs
import string # For Short IDs
import json # For parsing Gemini's response
import time # For handling AI retry delays
from datetime import datetime, timezone # NEW: For Timestamp Math
import math # NEW: For calculating bed hours
from dotenv import load_dotenv

# Load the environment variables before doing anything else
load_dotenv()

app = Flask(__name__)

# --- Configuration ---
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")

# Quick safety check to catch missing keys early
if not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError("Supabase keys are missing! Please check your .env file.")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# Initialize the new Gemini SDK
gemini_client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))

# --- Helper Function for Short IDs ---
def generate_short_id():
    # Generates a code like 'PT-A8F3K9'
    chars = string.ascii_uppercase + string.digits
    random_str = ''.join(random.choices(chars, k=6))
    return f"PT-{random_str}"

# --- UI Routes ---

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/dashboard')
def dashboard():
    return render_template('dashboard.html')

@app.route('/receptionist')
def receptionist_dashboard():
    return render_template('receptionist.html')

@app.route('/doctor')
def doctor_dashboard():
    return render_template('doctor.html')

@app.route('/pharmacy')
def pharmacy_dashboard():
    return render_template('pharmacy.html')

@app.route('/billing')
def billing_dashboard():
    return render_template('billing.html')


# --- API Endpoints ---

# ==========================================
# --- MASTER ADMIN DASHBOARD ---
# ==========================================

@app.route('/admin')
def admin_dashboard(): 
    return render_template('admin.html')

@app.route('/api/admin/stats', methods=['GET'])
def admin_stats():
    try:
        # 1. Calculate Total Hospital Revenue
        rev_res = supabase.table("visits").select("total_bill").eq("payment_status", "paid").execute()
        total_revenue = sum([float(v['total_bill']) for v in rev_res.data if v.get('total_bill')])
        
        # 2. Count Active Ward Admissions
        adm_res = supabase.table("admissions").select("id", count="exact").eq("status", "active").execute()
        
        # 3. Count Low Stock Medicines (< 50 pills)
        inv_res = supabase.table("inventory").select("id", count="exact").lt("stock_count", 50).execute()
        
        # 4. Count Total Registered Patients
        pat_res = supabase.table("patients").select("id", count="exact").execute()
        
        return jsonify({
            "status": "success", 
            "data": {
                "revenue": total_revenue,
                "admissions": adm_res.count,
                "low_stock": inv_res.count,
                "total_patients": pat_res.count
            }
        }), 200
    except Exception as e: 
        print(f"ADMIN STATS ERROR: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 400

@app.route('/api/admin/comprehensive_data', methods=['GET'])
def admin_comprehensive():
    try:
        # 1. FINANCIAL BREAKDOWN
        rev_res = supabase.table("visits").select("total_bill, consultation_bill, pharmacy_bill, bed_bill").eq("payment_status", "paid").execute()
        gross_rev, consult_rev, pharm_rev, bed_rev = 0, 0, 0, 0
        for v in rev_res.data:
            gross_rev += float(v.get('total_bill') or 0)
            consult_rev += float(v.get('consultation_bill') or 0)
            pharm_rev += float(v.get('pharmacy_bill') or 0)
            bed_rev += float(v.get('bed_bill') or 0)
            
        # 2. STAFF & PAYROLL
        staff_res = supabase.table("staff_directory").select("*").order("id").execute()
        total_payroll = sum([float(s.get('monthly_salary') or 0) for s in staff_res.data])
        
        # 3. DEPARTMENT TRAFFIC & CLINICAL QUALITY
        visits_res = supabase.table("visits").select("doctor_specialty_requested, reoccurring_problem").execute()
        traffic_map = {}
        
        for v in visits_res.data:
            dept = v.get('doctor_specialty_requested') or 'unknown'
            if dept not in traffic_map:
                traffic_map[dept] = {"total_visits": 0, "failed": 0}
            
            traffic_map[dept]["total_visits"] += 1
            if v.get('reoccurring_problem'):
                traffic_map[dept]["failed"] += 1
                
        # Format metrics for the frontend
        dept_metrics = []
        for dept, stats in traffic_map.items():
            failure_rate = (stats["failed"] / stats["total_visits"] * 100) if stats["total_visits"] > 0 else 0
            dept_metrics.append({
                "department": dept.upper(),
                "visit_count": stats["total_visits"],
                "reoccurrences": stats["failed"],
                "failure_rate": round(failure_rate, 1)
            })
            
        return jsonify({
            "status": "success",
            "finances": {
                "gross": gross_rev, "consult": consult_rev, "pharmacy": pharm_rev, 
                "bed": bed_rev, "payroll": total_payroll, "net": gross_rev - total_payroll
            },
            "staff": staff_res.data,
            "quality": dept_metrics # This now includes traffic counts
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

@app.route('/api/admin/add_staff', methods=['POST'])
def add_staff():
    data = request.json
    try:
        supabase.table("staff_directory").insert({
            "full_name": data['full_name'],
            "role": data['role'],
            "department": data['department'],
            "monthly_salary": float(data['salary'])
        }).execute()
        return jsonify({"status": "success", "message": "Staff member added successfully."}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

# Keep your existing pricing update routes
@app.route('/api/admin/update_bed_rate', methods=['POST'])
def update_bed_rate():
    data = request.json
    try:
        supabase.table("beds").update({"hourly_rate": float(data['hourly_rate'])}).eq("id", data['id']).execute()
        return jsonify({"status": "success"}), 200
    except Exception as e: return jsonify({"status": "error"}), 400

@app.route('/api/admin/update_med_price', methods=['POST'])
def update_med_price():
    data = request.json
    try:
        supabase.table("inventory").update({"unit_price": float(data['unit_price'])}).eq("id", data['id']).execute()
        return jsonify({"status": "success"}), 200
    except Exception as e: return jsonify({"status": "error"}), 400

# 1. Fetch Patient, Latest Vitals, and History
@app.route('/api/get_patient/<patient_id>', methods=['GET'])
def get_patient(patient_id):
    try:
        # Get personal details
        patient_res = supabase.table("patients").select("*").eq("id", patient_id).execute()
        
        if len(patient_res.data) > 0:
            patient_data = patient_res.data[0]
            
            # Get ALL visits to build the history timeline
            visit_res = supabase.table("visits").select("*").eq("patient_id", patient_id).order("created_at", desc=True).execute()
            all_visits = visit_res.data
            latest_visit = all_visits[0] if len(all_visits) > 0 else {}
            
            return jsonify({
                "status": "success", 
                "data": patient_data, 
                "visit": latest_visit,
                "history": all_visits
            }), 200
        else:
            return jsonify({"status": "error", "message": "Patient not found"}), 404

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

# 2. Fetch the Filtered Waiting Room Queue
@app.route('/api/get_queue', methods=['GET'])
def get_queue():
    try:
        dept = request.args.get('dept', 'all')
        
        # Start query: Only get patients whose status is 'waiting'
        query = supabase.table("visits") \
            .select("id, patient_id, created_at, doctor_specialty_requested, status, patients(full_name)") \
            .eq("status", "waiting")
        
        # Apply doctor's department filter if selected
        if dept != 'all':
            query = query.eq("doctor_specialty_requested", dept)
            
        response = query.order("created_at", desc=True).limit(15).execute()
        
        return jsonify({"status": "success", "data": response.data}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

# 3. Book Slot & Initial Triage
@app.route('/api/book_slot', methods=['POST'])
def book_slot():
    data = request.json
    
    # Check if the frontend sent an existing patient ID. If not, generate a new one.
    patient_id = data.get('patient_id')
    is_new_patient = False
    
    if not patient_id:
        patient_id = generate_short_id()
        is_new_patient = True
        
    raw_symptoms = data.get('symptoms')
    
    # AI Triage with Retry Logic (Exponential Backoff)
    ai_prompt = f"Analyze these patient symptoms: '{raw_symptoms}'. Provide a 2-sentence clinical summary and identify potential urgency level (Low, Medium, High)."
    clinical_summary = "AI Summary unavailable at this time."
    max_retries = 3
    
    for attempt in range(max_retries):
        try:
            ai_response = gemini_client.models.generate_content(model='gemini-2.5-flash', contents=ai_prompt)
            clinical_summary = ai_response.text
            break # Success! Break out of the retry loop
        except Exception as e:
            error_message = str(e)
            print(f"Triage AI Attempt {attempt + 1} Failed: {error_message}")
            if ("503" in error_message or "429" in error_message) and attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            break # If it's a different error, stop trying

    try:
        if is_new_patient:
            patient_data = {
                "id": patient_id,
                "full_name": data.get('fullName'),
                "phone": data.get('phone'),
                "dob": data.get('dob'),
                "age": data.get('age') 
            }
            supabase.table("patients").insert(patient_data).execute()

        visit_data = {
            "patient_id": patient_id,
            "doctor_specialty_requested": data.get('department'),
            "raw_symptoms": raw_symptoms,
            "ai_summary": clinical_summary,
            "is_revisit": data.get('isRevisit'),
            "reoccurring_problem": data.get('isReoccurring'),
            "blood_pressure": data.get('bloodPressure'),
            "heart_rate": data.get('heartRate'),
            "temperature": data.get('temperature'),
            "spo2": data.get('spo2'),
            "status": "waiting" 
        }
        supabase.table("visits").insert(visit_data).execute()

        return jsonify({"status": "success", "patient_id": patient_id, "ai_triage": clinical_summary}), 200

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400
    

# 4. UPDATED: Complete the Visit (Doctor) -> Handles Admission Recommendation
@app.route('/api/complete_visit', methods=['POST'])
def complete_visit():
    data = request.json
    visit_id = data.get('visit_id')
    prescriptions = data.get('prescriptions')
    recommend_admission = data.get('recommend_admission', False) # NEW FLAG
    
    try:
        # If admitted, send to Receptionist Bed Queue. If not, send to Pharmacy/Billing.
        new_status = "pending_admission" if recommend_admission else "completed"
        
        supabase.table("visits").update({
            "status": new_status,
            "prescriptions": prescriptions,
            "admission_recommended": recommend_admission
        }).eq("id", visit_id).execute()
        
        return jsonify({"status": "success", "message": "Consultation Complete."}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400


# ==========================================
# --- NEW: ADMISSION & BED ROUTING ---
# ==========================================

# RECEPTIONIST: Get Admission Queue
@app.route('/api/get_admission_queue', methods=['GET'])
def get_admission_queue():
    try:
        response = supabase.table("visits") \
            .select("id, patient_id, created_at, doctor_specialty_requested, patients(full_name)") \
            .eq("status", "pending_admission") \
            .execute()
        return jsonify({"status": "success", "data": response.data}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

# RECEPTIONIST: Actually Admit the Patient (Starts the Clock)
# UPDATED: Admit patient to a specific physical bed_id
@app.route('/api/admit_patient', methods=['POST'])
def admit_patient():
    data = request.json
    visit_id = data.get('visit_id')
    
    try:
        # 1. Force bed_id to be an integer so Supabase accepts it!
        bed_id = int(data.get('bed_id')) 
        
        # Fetch the specific bed details to save the rate
        bed_res = supabase.table("beds").select("*").eq("id", bed_id).execute()
        if not bed_res.data: 
            return jsonify({"status": "error", "message": "Bed not found"}), 404
        
        bed = bed_res.data[0]
        
        if bed['status'] == 'occupied': 
            return jsonify({"status": "error", "message": "Bed is already occupied!"}), 400

        # Mark bed as occupied
        supabase.table("beds").update({"status": "occupied"}).eq("id", bed_id).execute()

        # Create Admission Record
        supabase.table("admissions").insert({
            "visit_id": visit_id,
            "patient_id": data.get('patient_id'),
            "bed_id": bed_id,
            "bed_type": bed['bed_type'],
            "hourly_rate": bed['hourly_rate'],
            "status": "active"
        }).execute()
        
        # Move visit forward
        supabase.table("visits").update({"status": "admitted"}).eq("id", visit_id).execute()
        return jsonify({"status": "success", "message": f"Patient Admitted to Room {bed['room_number']}."}), 200
        
    except Exception as e:
        # 2. Print the exact Supabase error to your terminal!
        print(f"ADMISSION DATABASE ERROR: {str(e)}") 
        return jsonify({"status": "error", "message": str(e)}), 400
# ==========================================
# --- PHARMACY PORTAL ENDPOINTS ---
# ==========================================

# ==========================================
# --- PHARMACY PORTAL ENDPOINTS ---
# ==========================================

@app.route('/api/get_pharmacy_queue', methods=['GET'])
def get_pharmacy_queue():
    try:
        # Fetch visits that are out of the doctor's office, including admitted patients
        response = supabase.table("visits") \
            .select("id, patient_id, created_at, prescriptions, status, patients(full_name, age, phone)") \
            .in_("status", ["completed", "pending_admission", "admitted"]) \
            .order("created_at", desc=False).execute()
            
        # Only include visits that actually have prescriptions
        active_prescriptions = [v for v in response.data if v.get('prescriptions') and len(v.get('prescriptions')) > 0]
        
        return jsonify({"status": "success", "data": active_prescriptions}), 200
    except Exception as e: 
        return jsonify({"status": "error", "message": str(e)}), 400

# NEW: Fetch live medicine inventory
@app.route('/api/get_inventory', methods=['GET'])
def get_inventory():
    try:
        response = supabase.table("inventory").select("*").order("med_name").execute()
        return jsonify({"status": "success", "data": response.data}), 200
    except Exception as e: return jsonify({"status": "error", "message": str(e)}), 400

# UPDATED: Dispense Meds AND Deduct from Inventory
@app.route('/api/dispense_meds', methods=['POST'])
def dispense_meds():
    data = request.json
    visit_id = data.get('visit_id')
    # Use the edited prescriptions sent from the UI
    final_prescriptions = data.get('prescriptions', [])
    
    total_pharmacy_bill = 0
    
    try:
        for rx in final_prescriptions:
            med_name = rx.get('med', '')
            # Get the EDITED number of days from the pharmacist
            dispensed_days = int(rx.get('days', 0))
            pills_to_deduct = dispensed_days * 2 # Assuming 2 pills/day
            
            # Find the medicine to get its UNIT PRICE and update stock
            search_res = supabase.table("inventory").select("*").ilike("med_name", f"%{med_name[:4]}%").execute()
            
            if len(search_res.data) > 0:
                med_item = search_res.data[0]
                unit_price = med_item.get('unit_price', 0)
                
                # Calculate cost for THIS medicine
                item_cost = pills_to_deduct * unit_price
                total_pharmacy_bill += item_cost
                
                # Update Inventory Stock
                new_stock = max(0, med_item['stock_count'] - pills_to_deduct)
                supabase.table("inventory").update({"stock_count": new_stock}).eq("id", med_item['id']).execute()

        # Update the Visit: Mark dispensed AND save the calculated bill for analytics
        supabase.table("visits").update({
            "status": "dispensed",
            "pharmacy_bill": total_pharmacy_bill,
            "prescriptions": final_prescriptions # Save the edited counts too
        }).eq("id", visit_id).execute()

        return jsonify({
            "status": "success", 
            "message": "Dispensed successfully", 
            "final_bill": total_pharmacy_bill
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

@app.route('/api/pharmacy_history', methods=['GET'])
def pharmacy_history():
    try:
        response = supabase.table("visits").select("id, patient_id, created_at, prescriptions, pharmacy_bill, patients(full_name)").in_("status", ["dispensed", "paid"]).order("created_at", desc=True).execute()
        return jsonify({"status": "success", "data": [v for v in response.data if v.get('prescriptions') and len(v.get('prescriptions')) > 0]}), 200
    except Exception as e: return jsonify({"status": "error", "message": str(e)}), 400
    
# NEW: Bulletproof Ward Directory Fetcher
@app.route('/api/get_ward_directory', methods=['GET'])
def get_ward_directory():
    try:
        # 1. Get all physical beds
        beds_res = supabase.table("beds").select("*").order("room_number").execute()
        
        # 2. Get active admissions
        admin_res = supabase.table("admissions").select("bed_id, patient_id").eq("status", "active").execute()
        
        # 3. Manual matching (Bypasses Supabase Schema Cache errors)
        occupied_map = {}
        for admin in admin_res.data:
            pat_id = admin.get('patient_id')
            if pat_id:
                # Fetch patient name directly
                pat_res = supabase.table("patients").select("full_name").eq("id", pat_id).execute()
                if pat_res.data:
                    occupied_map[admin['bed_id']] = {"full_name": pat_res.data[0]['full_name']}
        
        # 4. Attach patient details to the bed data for the frontend
        beds_data = []
        for bed in beds_res.data:
            bed['patient'] = occupied_map.get(bed['id'], None)
            beds_data.append(bed)
            
        return jsonify({"status": "success", "data": beds_data}), 200
    except Exception as e:
        print(f"WARD DIRECTORY ERROR: {str(e)}") # Prints error to your terminal for debugging!
        return jsonify({"status": "error", "message": str(e)}), 400



# ==========================================
# --- BILLING & CASHIER ENDPOINTS ---
# ==========================================

# NEW: Update stock count for a specific medicine (Restock/Edit)
@app.route('/api/update_inventory', methods=['POST'])
def update_inventory():
    data = request.json
    try:
        med_id = data.get('id')
        new_count = int(data.get('stock_count'))
        
        supabase.table("inventory").update({
            "stock_count": new_count,
            "last_restocked": datetime.now(timezone.utc).isoformat()
        }).eq("id", med_id).execute()
        
        return jsonify({"status": "success", "message": "Stock updated successfully."}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

@app.route('/api/get_billing_queue', methods=['GET'])
def get_billing_queue():
    try:
        response = supabase.table("visits") \
            .select("id, patient_id, created_at, doctor_specialty_requested, prescriptions, status, payment_status, pharmacy_bill, patients(full_name, phone)") \
            .in_("status", ["completed", "dispensed", "admitted"]) \
            .eq("payment_status", "unpaid") \
            .order("created_at", desc=False).execute()
            
        valid_billing_patients = []
        for v in response.data:
            has_meds = v.get('prescriptions') and len(v.get('prescriptions')) > 0
            
            # THE FIX: If they have medicine, but the status is NOT 'dispensed', 
            # hide them from the cashier because the pharmacy isn't done with them yet!
            if has_meds and v.get('status') != 'dispensed':
                continue
                
            valid_billing_patients.append(v)

        return jsonify({"status": "success", "data": valid_billing_patients}), 200
    except Exception as e: 
        return jsonify({"status": "error", "message": str(e)}), 400

# NEW: Calculate Dynamic Bed Timestamps for Invoices
@app.route('/api/get_invoice_data/<visit_id>', methods=['GET'])
def get_invoice_data(visit_id):
    try:
        # Get Visit info
        visit_res = supabase.table("visits").select("*, patients(full_name, phone)").eq("id", visit_id).execute()
        if not visit_res.data:
            return jsonify({"status": "error", "message": "Visit not found"}), 404
        visit_data = visit_res.data[0]
        
        # Get Admission Info
        admin_res = supabase.table("admissions").select("*").eq("visit_id", visit_id).eq("status", "active").execute()
        
        bed_cost = 0
        bed_hours = 0
        bed_type = "None"
        
        if len(admin_res.data) > 0:
            admission = admin_res.data[0]
            bed_type = admission.get('bed_type')
            hourly_rate = admission.get('hourly_rate')
            
            # Timestamp Math
            admitted_at = datetime.fromisoformat(admission.get('admitted_at').replace('Z', '+00:00'))
            now = datetime.now(timezone.utc)
            
            time_diff = now - admitted_at
            bed_hours = math.ceil(time_diff.total_seconds() / 3600)
            
            if bed_hours == 0: bed_hours = 1 
            
            bed_cost = bed_hours * hourly_rate

        return jsonify({
            "status": "success", 
            "visit": visit_data,
            "admission": {
                "bed_type": bed_type,
                "hours": bed_hours,
                "calculated_cost": bed_cost
            }
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400


# UPDATED: Process Payment & Automatically Free Up the Bed
@app.route('/api/process_payment', methods=['POST'])
def process_payment():
    data = request.json
    visit_id = data.get('visit_id')
    
    try:
        print(f"\n--- PROCESSING DISCHARGE FOR VISIT: {visit_id} ---")
        
        # 1. Update the Visit Record to 'paid'
        supabase.table("visits").update({
            "payment_status": "paid",
            "status": "paid", # This removes them from all active queues
            "total_bill": data.get('total_amount', 0),
            "consultation_bill": data.get('consult_cost', 0),
            "pharmacy_bill": data.get('pharmacy_cost', 0),
            "bed_type": data.get('bed_type', 'none'),
            "bed_days": data.get('bed_hours', 0),
            "bed_bill": data.get('bed_cost', 0)
        }).eq("id", visit_id).execute()
        print("✓ Visit marked as paid.")
        
        # 2. Check if this patient was occupying a bed
        admin_res = supabase.table("admissions").select("id, bed_id").eq("visit_id", visit_id).eq("status", "active").execute()
        
        if len(admin_res.data) > 0:
            admission_id = admin_res.data[0]['id']
            bed_id = admin_res.data[0].get('bed_id')
            
            print(f"✓ Found active admission record. Occupying Bed ID: {bed_id}")
            
            # 3. Close out the admission record (Stop the clock)
            supabase.table("admissions").update({
                "status": "discharged",
                "discharged_at": datetime.now(timezone.utc).isoformat()
            }).eq("id", admission_id).execute()
            print("✓ Admission clock stopped.")
            
            # 4. CRITICAL FIX: Mark the physical bed as 'available'
            if bed_id:
                supabase.table("beds").update({
                    "status": "available"
                }).eq("id", bed_id).execute()
                print(f"✓ SUCCESS: Bed {bed_id} is now AVAILABLE for the next patient!")
            else:
                print("⚠ WARNING: Admission had no specific bed_id attached.")
        else:
            print("✓ Patient was an outpatient (No bed to free up).")
            
        print("--- DISCHARGE COMPLETE ---\n")
            
        return jsonify({"status": "success", "message": "Payment cleared. Patient Discharged and Bed Vacated."}), 200
        
    except Exception as e:
        print(f"⚠ PAYMENT ERROR: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 400
# ==========================================
# --- PREDICTIVE ML ENDPOINT ---
# ==========================================

@app.route('/api/predict_readmission', methods=['POST'])
def predict_readmission():
    data = request.json
    
    age = data.get('age')
    days_in_hospital = data.get('days_in_hospital')
    num_previous_visits = data.get('num_previous_visits')
    severity_score = data.get('severity_score')

    ai_prompt = f"""
    You are an expert Healthcare Economics and Clinical Triage AI.
    Analyze the following patient data upon discharge:
    - Age: {age}
    - Days spent in hospital: {days_in_hospital}
    - Number of previous hospital visits this year: {num_previous_visits}
    - Illness Severity Score (1-10): {severity_score}

    Calculate the estimated risk of this patient being readmitted within 30 days.
    Provide a risk percentage (0-100), a risk tier ("Low Risk", "Moderate Risk", or "High Risk"), 
    and a short 1-sentence clinical recommendation.

    You MUST respond ONLY with a valid JSON object using this exact structure, with no markdown formatting or extra text:
    {{
        "risk_percentage": 75,
        "risk_tier": "High Risk",
        "recommendation": "Require follow-up telehealth call within 48 hours."
    }}
    """

    max_retries = 3
    
    for attempt in range(max_retries):
        try:
            ai_response = gemini_client.models.generate_content(
                model='gemini-2.5-flash',
                contents=ai_prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                )
            )
            
            prediction_result = json.loads(ai_response.text)

            return jsonify({
                "status": "success", 
                "readmission_risk_percentage": prediction_result.get("risk_percentage"),
                "risk_tier": prediction_result.get("risk_tier"),
                "recommendation": prediction_result.get("recommendation")
            }), 200

        except Exception as e:
            error_message = str(e)
            print(f"API Attempt {attempt + 1} Failed: {error_message}")
            
            if ("503" in error_message or "429" in error_message) and attempt < max_retries - 1:
                sleep_time = 2 ** attempt 
                print(f"Retrying in {sleep_time} seconds...")
                time.sleep(sleep_time)
                continue 
            else:
                return jsonify({
                    "status": "error", 
                    "message": "The AI Prediction Engine is currently experiencing high traffic. Please try again in a moment."
                }), 503

if __name__ == '__main__':
    app.run(debug=True)