# ===================== IMPORTS =====================
import os
import sqlite3
import uuid
import pathlib
import torch
from datetime import datetime
import yaml
import smtplib
import requests as http_requests
import json

from flask import Flask, jsonify, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from flask_socketio import SocketIO, emit, join_room
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'wverihdfuvuwi2482')

EMAIL_ADDRESS = "c9074hai@gmail.com"
EMAIL_PASSWORD = "dnhd qnaf dklq jshy"  
ADMIN_EMAIL = "deeplearning251@gmail.com"

# ===================== AI AUTO-PROCESS CONFIG =====================
AUTO_RESOLUTIONS = {
    "broken streetlight": {
        "resolution": "Issue: Broken Streetlight detected. Action: Maintenance team assigned for repair. Timeline: 48 hours.",
        "status": "in_progress"
    },
    "damaged footpath": {
        "resolution": "Issue: Damaged Sidewalk/Footpath detected. Action: Inspection scheduled by Civil Works department.",
        "status": "in_progress"
    },
    "sidewalk": {
        "resolution": "Issue: Damaged Sidewalk/Footpath detected. Action: Inspection scheduled by Civil Works department.",
        "status": "in_progress"
    },
    "flood": {
        "resolution": "Issue: Flooding detected. Action: Emergency Drainage team dispatched to the coordinates.",
        "status": "in_progress"
    },
    "garbage": {
        "resolution": "Issue: Garbage accumulation detected. Action: Sanitation truck scheduled for immediate pickup.",
        "status": "resolved"
    },
    "open manhole": {
        "resolution": "Issue: Open Manhole detected. Action: URGENT - Safety barrier installation and cover replacement initiated.",
        "status": "in_progress"
    },
    "sewage": {
        "resolution": "Issue: Sewage Leak detected. Action: Water and Sewerage Board alerted for leak containment.",
        "status": "in_progress"
    },
    "water leakage": {
        "resolution": "Issue: Water Leakage detected. Action: Pipeline repair team notified for pressure check and fix.",
        "status": "in_progress"
    },
    "water leak": {
        "resolution": "Issue: Water Leakage detected. Action: Pipeline repair team notified for pressure check and fix.",
        "status": "in_progress"
    }
}

def auto_process_complaint(complaint_id, result_text, title="", description=""):
    """Automatically updates complaint based on AI detection or text fallback."""
    primary_issue = None
    
    # 1. Try matching by detection result
    if result_text and result_text != "No object detected":
        detection_list = [d.strip().lower() for d in result_text.split(',')]
        for d in detection_list:
            if d in AUTO_RESOLUTIONS:
                primary_issue = d
                break

    # 2. Fallback: Search in title/description if no detection match
    if not primary_issue:
        search_text = f"{title} {description}".lower()
        # Sort keys by length descending to match longest phrases first (e.g. 'water leakage' before 'water')
        sorted_keys = sorted(AUTO_RESOLUTIONS.keys(), key=len, reverse=True)
        for key in sorted_keys:
            if key in search_text:
                primary_issue = key
                break
                
    if primary_issue:
        config = AUTO_RESOLUTIONS[primary_issue]
        conn = get_db_connection()
        conn.execute(
            "UPDATE complients SET result = ?, status = ? WHERE id = ?",
            (config['resolution'], config['status'], complaint_id)
        )
        conn.commit()
        conn.close()
        
        # Broadcast the update in real-time
        try:
            socketio.emit('complaint_update', {
                'id': complaint_id,
                'status': config['status'],
                'result': config['resolution']
            }, namespace='/')
            print(f"Real-time broadcast for ID {complaint_id}")
        except Exception as e:
            print(f"SocketIO broadcast error: {e}")

        print(f"AI Auto-processed (matched '{primary_issue}'): ID {complaint_id}")
        return True
    return False

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config['DATABASE'] = os.path.join(BASE_DIR, 'database.db')
app.config['COMPLAINT_UPLOAD_FOLDER'] = os.path.join(BASE_DIR, 'static', 'uploads', 'complaints')
app.config['PROFILE_UPLOAD_FOLDER'] = os.path.join(BASE_DIR, 'static', 'profiles')
app.config['DETECTION_FOLDER'] = os.path.join(BASE_DIR, 'static', 'detections')

os.makedirs(app.config['COMPLAINT_UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['PROFILE_UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['DETECTION_FOLDER'], exist_ok=True)


def load_class_names():
    if os.path.exists("data.yaml"):
        with open("data.yaml", "r") as f:
            data = yaml.safe_load(f)
        return data["names"]
    return []

def get_db_connection():
    conn = sqlite3.connect(app.config['DATABASE'])
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    with conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                number TEXT,
                password TEXT NOT NULL,
                image_path TEXT,
                role TEXT DEFAULT 'user'
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS complients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT,
                image_path TEXT,
                result TEXT,
                user_email TEXT,
                status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
    conn.close()

def allowed_file(filename, filetype):
    if filetype == 'image':
        allowed_extensions = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
        return '.' in filename and filename.rsplit('.', 1)[1].lower() in allowed_extensions
    return False

@app.context_processor
def inject_current_year():
    return {'current_year': datetime.now().year}

@app.route('/')
def index():
    return render_template('index.html', title="Home")

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        number = request.form['number']
        password = request.form['password']
        profile_image = request.files['profile_image']
        role = request.form['role']

        filename = None
        if profile_image and allowed_file(profile_image.filename, 'image'):
            filename = secure_filename(profile_image.filename)
            image_path = os.path.join(app.config['PROFILE_UPLOAD_FOLDER'], filename)
            profile_image.save(image_path)
        
        hashed_password = generate_password_hash(password)
        conn = get_db_connection()
        try:
            conn.execute(
                'INSERT INTO users (name, email, number, password, image_path, role) VALUES (?, ?, ?, ?, ?, ?)',
                (name, email, number, hashed_password, filename, role)
            )
            conn.commit()
            flash('Registration successful. Please login.', 'success')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Email already exists.', 'danger')
        finally:
            conn.close()
    return render_template('register.html', title="Register")

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        conn.close()
        if user and check_password_hash(user['password'], password):
            session['email'] = user['email']
            session['name'] = user['name']
            session['role'] = user['role']
            flash('Login successful!', 'success')
            return redirect(url_for('admin_dashboard' if user['role'] == 'admin' else 'index'))
        else:
            flash('Invalid email or password', 'danger')
    return render_template('login.html', title="Login")

@app.route('/contact')
def contact():
    return render_template('contact.html')

@app.route('/profile')
def profile():
    if 'email' not in session:
        return redirect(url_for('login'))
    conn = get_db_connection()
    user = conn.execute("SELECT * FROM users WHERE email = ?", (session['email'],)).fetchone()
    conn.close()
    return render_template('profile.html', user=user)

# YOLO Integration — lazy loaded (only when first complaint is submitted)
_yolo_model = None   # loaded on first use, not at startup

def get_yolo_model():
    global _yolo_model
    if _yolo_model is not None:
        return _yolo_model
    try:
        weights = resolve_yolo_weights_path()
        if weights:
            _yolo_model = torch.hub.load('ultralytics/yolov5', 'custom', path=weights, force_reload=False)
        else:
            _yolo_model = torch.hub.load('ultralytics/yolov5', 'yolov5s', pretrained=True)
        _yolo_model.conf = 0.15
        print("✅ YOLO model loaded successfully.")
    except Exception as e:
        print(f"⚠️  YOLO model could not be loaded: {e}")
        _yolo_model = None
    return _yolo_model

def resolve_yolo_weights_path():
    candidates = [
        os.path.join(BASE_DIR, 'yolov5s.pt'),
        os.path.join(os.path.dirname(BASE_DIR), 'yolov5s.pt'),
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return None

def run_yolo_detection(image_path, detection_folder, filename):
    import cv2
    model = get_yolo_model()
    if model is None:
        return None, "No object detected"
    img = cv2.imread(image_path)
    if img is None: return None, "Error"
    results = model(img)
    detected = list(set([model.names[int(cls)] for *box, conf, cls in results.xyxy[0]]))
    result_text = ", ".join(detected) if detected else "No object detected"
    results.render()
    cv2.imwrite(os.path.join(detection_folder, filename), img)
    return f"detections/{filename}", result_text

@app.route('/complaint', methods=['GET', 'POST'])
def complaint():
    if 'email' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        title, desc = request.form.get('title'), request.form.get('description')
        img_file = request.files.get('complaint_image')
        if not title or not desc or not img_file:
            flash('Missing fields', 'danger'); return redirect(request.url)
        if not img_file.filename or not allowed_file(img_file.filename, 'image'):
            flash('Please upload a valid image file.', 'danger'); return redirect(request.url)
        
        ext = secure_filename(img_file.filename).rsplit('.', 1)[1].lower()
        unique_name = f"{uuid.uuid4().hex}.{ext}"
        upload_path = os.path.join(app.config['COMPLAINT_UPLOAD_FOLDER'], unique_name)
        img_file.save(upload_path)

        det_folder = app.config['DETECTION_FOLDER']
        det_path, res_text = run_yolo_detection(upload_path, det_folder, unique_name)

        conn = get_db_connection()
        cursor = conn.execute("INSERT INTO complients (title, description, image_path, result, user_email) VALUES (?, ?, ?, ?, ?)",
                     (title, desc, det_path, res_text, session['email']))
        conn.commit()
        complaint_id = cursor.lastrowid
        conn.close()

        auto_process_complaint(complaint_id, res_text, title, desc)
        flash('Complaint filed successfully.', 'success')
        return redirect(url_for('my_complaints'))
    return render_template('complaint.html', title="File Complaint")

@app.route('/my_complaints')
def my_complaints():
    if 'email' not in session: return redirect(url_for('login'))
    conn = get_db_connection()
    complaints = conn.execute("SELECT * FROM complients WHERE user_email = ?", (session['email'],)).fetchall()
    conn.close()
    return render_template('my_complaints.html', complaints=complaints)

@app.route('/admin_dashboard')
def admin_dashboard():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    u_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    
    # Get total and resolved counts
    total_c = conn.execute("SELECT COUNT(*) FROM complients").fetchone()[0]
    resolved_c = conn.execute("SELECT COUNT(*) FROM complients WHERE status = 'resolved'").fetchone()[0]
    
    # Calculate resolving rate
    res_rate = (resolved_c / total_c * 100) if total_c > 0 else 0
    
    # Get recent complaints for a small feed
    recent = conn.execute("SELECT * FROM complients ORDER BY id DESC LIMIT 5").fetchall()
    
    conn.close()
    return render_template('admin_dashboard.html', 
                          total_users=u_count, 
                          total_complaints=total_c,
                          resolved_count=resolved_c,
                          resolving_rate=round(res_rate, 1),
                          recent_activity=recent)

@app.route('/admin/complaints')
def admin_complaints():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    complaints = conn.execute("SELECT * FROM complients").fetchall()
    conn.close()
    return render_template('admin_complaints.html', complaints=complaints)

@app.route('/admin/users')
def admin_users():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    users = conn.execute("SELECT * FROM users").fetchall()
    conn.close()
    return render_template('admin_users.html', users=users)

@app.route('/admin/delete-user/<int:user_id>', methods=['POST'])
def delete_user(user_id):
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    user = conn.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user or user['role'] == 'admin':
        conn.close(); return redirect(url_for('admin_users'))
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit(); conn.close()
    return redirect(url_for('admin_users'))

@app.route('/admin/complaint/delete/<int:complaint_id>', methods=['POST'])
def delete_complaint(complaint_id):
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    conn.execute("DELETE FROM complients WHERE id = ?", (complaint_id,))
    conn.commit(); conn.close()
    return redirect(url_for('admin_complaints'))

@app.route('/admin/complaint/edit/<int:complaint_id>', methods=['GET', 'POST'])
def admin_complaint_edit(complaint_id):
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    complaint = conn.execute("SELECT * FROM complients WHERE id = ?", (complaint_id,)).fetchone()
    if request.method == 'POST':
        conn.execute("UPDATE complients SET result = ?, status = ? WHERE id = ?", (request.form['result'], request.form['status'], complaint_id))
        conn.commit(); conn.close()
        return redirect(url_for('admin_complaints'))
    conn.close()
    return render_template('admin_complaint_edit.html', complaint=complaint, auto_resolutions=AUTO_RESOLUTIONS)

@app.route('/admin/complaint/auto-process/<int:complaint_id>', methods=['POST'])
def admin_auto_process(complaint_id):
    if session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    conn = get_db_connection()
    complaint = conn.execute("SELECT * FROM complients WHERE id = ?", (complaint_id,)).fetchone()
    conn.close()
    
    if complaint:
        success = auto_process_complaint(
            complaint_id, 
            complaint['result'], 
            complaint['title'], 
            complaint['description']
        )
        if success:
            flash(f"AI successfully processed complaint #{complaint_id}", "success")
        else:
            flash("AI could not determine a resolution for this complaint. Please handle manually.", "warning")
            
    return redirect(url_for('admin_complaints'))

@app.template_filter('time_ago')
def time_ago(value):
    if not value: return ''
    if isinstance(value, str):
        try: value = datetime.fromisoformat(value)
        except: return value
    diff = datetime.now() - value
    sec = diff.total_seconds()
    if sec < 60: return "just now"
    if sec < 3600: return f"{int(sec//60)}m ago"
    if sec < 86400: return f"{int(sec//3600)}h ago"
    return value.strftime("%b %d")

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

@app.route('/chat')
def user_chat():
    if 'email' not in session: return redirect(url_for('login'))
    return render_template('user_chat.html', room_id=session['email'], user_name=session['name'])

@app.route('/admin/chat/<user_email>')
def admin_chat(user_email):
    if session.get('role') != 'admin': return redirect(url_for('login'))
    return render_template('admin_chat.html', room_id=user_email, user_name=session['name'])

@app.route('/admin/online-users')
def admin_online_users():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    return render_template('online_users.html')

@app.route('/admin/chat-list')
def admin_chat_list():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    users = conn.execute("SELECT name, email FROM users WHERE role != 'admin'").fetchall()
    conn.close()
    return render_template('admin_chat_list.html', users=users)

@socketio.on('join')
def on_join(data):
    room, user = data['room'], data['user']
    join_room(room)
    emit('status', {'msg': f"{user} joined"}, room=room)

@socketio.on('send_message')
def handle_message(data):
    room, sender, msg = data['room'], data['user'], data['message']
    emit('receive_message', {'user': sender, 'msg': msg}, room=room)

# ===================== AI CHATBOT (SMART ENGINE) =====================
import random
import re

# ---------- Intent definitions ----------
# Each intent has: keywords (for scoring), responses (randomly picked for variety)
CHAT_INTENTS = [
    {
        "name": "greeting",
        "keywords": ["hello", "hi", "hey", "good morning", "good afternoon", "good evening",
                     "howdy", "greetings", "what's up", "whats up", "sup"],
        "responses": [
            "👋 Hello! I'm **GovAI Assistant**, your civic helper. How can I assist you today?",
            "Hi there! 😊 Welcome to GovAI Tracker — your AI-powered civic complaint platform. What can I help you with?",
            "Hey! Great to see you here. I'm here to help you report civic issues, track complaints, and more. What do you need?"
        ]
    },
    {
        "name": "who_are_you",
        "keywords": ["who are you", "what are you", "your name", "introduce yourself",
                     "what is govai", "about you", "tell me about yourself", "what do you do"],
        "responses": [
            "I'm **GovAI Assistant** 🤖 — an AI chatbot built into the GovAI Tracker platform.\n\nI help citizens:\n• 📋 File civic complaints\n• 🔍 Track complaint status\n• 🤖 Understand AI detection\n• 💬 Navigate the platform\n\nHow can I help you today?",
            "I'm your smart civic assistant powered by GovAI! 🏛️\n\nThis platform uses **YOLOv5 AI** to automatically detect civic issues from photos you upload. I'm here to guide you through everything. Ask me anything!"
        ]
    },
    {
        "name": "file_complaint",
        "keywords": ["file", "complaint", "report", "submit", "raise", "lodge",
                     "how to report", "how do i report", "register complaint", "new complaint"],
        "responses": [
            "📋 **How to File a Complaint:**\n\n1️⃣ **Login** to your account (register if new)\n2️⃣ Click **'Report'** in the navigation bar\n3️⃣ Enter a **title** and **description** of the issue\n4️⃣ **Upload a photo** of the problem\n5️⃣ Click **Submit** — our AI will analyze it instantly!\n\nYour complaint is auto-tracked and you'll see it under 'My Reports'. 🎯",
            "To report a civic issue:\n\n✅ Go to the **Report** section from the navbar\n✅ Fill in the complaint title & description\n✅ Upload a **clear image** of the issue\n✅ Hit Submit!\n\nOur **YOLOv5 AI** scans your image and auto-assigns a resolution. No waiting! ⚡"
        ]
    },
    {
        "name": "ai_detection",
        "keywords": ["ai", "detection", "yolo", "yolov5", "detect", "image", "photo",
                     "how does ai work", "machine learning", "deep learning", "object detection",
                     "artificial intelligence", "how does it work", "scan"],
        "responses": [
            "🤖 **How AI Detection Works:**\n\nWhen you upload an image with your complaint:\n\n1. Our **YOLOv5** deep learning model scans the photo\n2. It identifies the type of civic issue automatically\n3. The system assigns a **resolution** and updates the **status** instantly\n4. You get real-time updates via the dashboard!\n\nThe model is trained on **7 civic issue classes** specific to urban infrastructure. 🏙️",
            "Our AI uses **YOLOv5** — a state-of-the-art object detection model! 🔍\n\nIt's trained to recognize:\n🔦 Broken streetlights\n🌊 Floods\n🗑️ Garbage\n🕳️ Open manholes\n💧 Water leakage & sewage\n🚶 Damaged footpaths\n\nOnce detected, it **auto-processes** your complaint — no manual review needed for common issues!"
        ]
    },
    {
        "name": "issue_types",
        "keywords": ["what issues", "type of issue", "what can i report", "categories",
                     "types of complaints", "what problems", "kind of issues", "list of issues",
                     "what type", "which issue", "reportable"],
        "responses": [
            "🚨 **You can report these civic issues:**\n\n🔦 Broken Streetlights\n🚶 Damaged Footpath / Sidewalk\n🌊 Flood / Waterlogging\n🗑️ Garbage Accumulation\n🕳️ Open Manhole\n💩 Sewage Leak\n💧 Water Leakage / Pipeline Burst\n\nOur AI automatically detects these from your uploaded photo and takes action! 📸",
            "GovAI currently handles **7 major civic issues:**\n\n1. Broken Streetlight 🔦\n2. Damaged Footpath 🚶\n3. Flood 🌊\n4. Garbage Dump 🗑️\n5. Open Manhole 🕳️\n6. Sewage Leak 💩\n7. Water Leakage 💧\n\nJust upload a photo — our AI does the rest automatically! 🤖"
        ]
    },
    {
        "name": "track_status",
        "keywords": ["track", "status", "my complaint", "check status", "where is",
                     "update", "complaint status", "progress", "my reports", "see my"],
        "responses": [
            "📍 **Tracking Your Complaint:**\n\nGo to **My Reports** from your profile dropdown to see all your complaints.\n\nEach complaint shows a status:\n🟡 **Pending** — received, awaiting review\n🔵 **In Progress** — team has been assigned\n✅ **Resolved** — issue has been fixed!\n\nYou also get **real-time updates** if the admin resolves it while you're online. ⚡",
            "To check your complaint status:\n\n1. Click your **profile icon** (top right)\n2. Select **'My Reports'**\n3. You'll see all your complaints with current status\n\n🟡 Pending → 🔵 In Progress → ✅ Resolved\n\nThe system updates in **real-time** using Socket.IO! 🔄"
        ]
    },
    {
        "name": "status_meaning",
        "keywords": ["pending", "in progress", "resolved", "what does status mean",
                     "status meaning", "what is pending", "what is resolved", "status explain"],
        "responses": [
            "📊 **Complaint Status Guide:**\n\n🟡 **Pending** — Your complaint has been received and is waiting to be processed by the system or admin.\n\n🔵 **In Progress** — A team has been assigned and work is underway to fix the issue.\n\n✅ **Resolved** — The issue has been successfully fixed! No further action needed.\n\nStatuses update automatically in real-time! 🔄",
            "Here's what each status means:\n\n🟡 **Pending** = Just submitted, being reviewed\n🔵 **In Progress** = Action team deployed\n✅ **Resolved** = Problem fixed!\n\nFor issues like **garbage**, the AI marks it resolved immediately after scheduling pickup. For others like floods or manholes, it stays 'In Progress' till completion. 🏗️"
        ]
    },
    {
        "name": "register",
        "keywords": ["register", "sign up", "create account", "new account", "join",
                     "how to register", "registration", "signup"],
        "responses": [
            "📝 **Creating an Account:**\n\n1️⃣ Click **'Register'** in the top navigation\n2️⃣ Fill in your name, email, phone number\n3️⃣ Set a secure password\n4️⃣ Upload a profile picture (optional)\n5️⃣ Click **Register** — you're in! 🎉\n\nOnce registered, you can immediately start filing complaints and chatting with support!",
            "To join GovAI Tracker:\n\n✅ Hit the **Register** button on the navbar\n✅ Enter your details (name, email, password)\n✅ Select your role as a citizen/user\n✅ Submit and **login** right away!\n\nRegistration is free and takes under a minute. 🚀"
        ]
    },
    {
        "name": "login",
        "keywords": ["login", "log in", "sign in", "signin", "password", "forgot password",
                     "cant login", "cannot login", "access account"],
        "responses": [
            "🔐 **Logging In:**\n\n1️⃣ Click **'Login'** on the navigation bar\n2️⃣ Enter your registered **email** and **password**\n3️⃣ Click **Login** — you'll be redirected to your dashboard!\n\nIf you forgot your password, please contact support via the **Contact** page or reach out through **live chat**. 💬",
            "To log in:\n\n✅ Click **Login** from the top navbar\n✅ Enter your **email** and **password**\n✅ Admin users are redirected to the Admin Dashboard\n✅ Regular users go to the main portal\n\nHaving trouble? Use the **live chat** to get help from our support team! 🙋"
        ]
    },
    {
        "name": "live_chat",
        "keywords": ["chat", "live chat", "support", "talk to human", "agent",
                     "speak to someone", "help", "chat support", "contact support"],
        "responses": [
            "💬 **Live Chat Support:**\n\nYou can chat **directly with our support team** in real-time!\n\n1️⃣ Make sure you're logged in\n2️⃣ Click **'Chat'** in the navbar\n3️⃣ Type your message — an admin will respond!\n\nAdmins can see all active chats from their dashboard. Response time is usually very quick during office hours. 🕐",
            "Our **live chat** connects you directly with a GovAI team member! 🧑‍💻\n\nJust click **Chat** in the navbar when logged in. Admins monitor all conversations from the admin panel and respond in real-time via Socket.IO technology.\n\nFor urgent issues like open manholes or floods, please also call emergency services! 🚨"
        ]
    },
    {
        "name": "admin",
        "keywords": ["admin", "administrator", "admin dashboard", "manage complaints",
                     "admin panel", "approve", "delete", "admin features"],
        "responses": [
            "🛡️ **Admin Features:**\n\nAdmins have access to a full management dashboard:\n\n📊 **Dashboard** — Overview of total users & complaints\n📋 **All Complaints** — View, edit, delete, or auto-process\n👥 **User Management** — View and remove users\n💬 **Chat** — Live chat with any citizen\n🤖 **AI Auto-Process** — Trigger AI resolution manually\n\nAdmins log in with their admin credentials and are auto-redirected to the admin panel. 🔑",
            "The **Admin Panel** lets authorized users:\n\n✅ View all complaints across all citizens\n✅ Manually trigger **AI auto-processing**\n✅ Update complaint status and resolution\n✅ Delete spam or invalid complaints\n✅ Chat live with any user\n✅ Monitor all registered users\n\nAdmin accounts must be created directly in the database or by another admin. 🔐"
        ]
    },
    {
        "name": "auto_resolve",
        "keywords": ["auto", "automatic", "auto process", "auto resolve", "automatically",
                     "ai resolve", "resolution", "how resolved", "automatically resolved"],
        "responses": [
            "⚡ **AI Auto-Resolution:**\n\nWhen you submit a complaint with a photo:\n\n1. **YOLOv5** scans and detects the issue\n2. The system matches it to a **resolution template**\n3. Status is auto-updated (e.g., garbage → **Resolved**, flood → **In Progress**)\n4. A **real-time broadcast** notifies everyone instantly!\n\nEven without a clear photo, it reads your **title & description** and tries to match! 🧠",
            "Our **AI auto-processing** works in two ways:\n\n🔍 **Image Detection** — YOLOv5 reads your photo and identifies the issue\n📝 **Text Fallback** — If image detection fails, it scans your complaint title and description for keywords\n\nMatched issues get instant resolutions. Admins can also manually trigger re-processing from the admin panel! 🔄"
        ]
    },
    {
        "name": "contact",
        "keywords": ["contact", "email", "phone", "reach", "get in touch", "support email",
                     "contact us", "helpdesk", "phone number"],
        "responses": [
            "📞 **Contact GovAI Support:**\n\n📧 Email: support@govai.com\n📱 Phone: +91 98765 43210\n📍 Location: Mangalore, India\n\nYou can also use our **Contact** page from the footer, or start a **live chat** for instant help! 💬",
            "Need to reach us? Here's how:\n\n✉️ **Email:** support@govai.com\n☎️ **Phone:** +91 98765 43210\n💬 **Live Chat:** Click 'Chat' when logged in\n📄 **Contact Form:** Available in the footer\n\nWe aim to respond within **1 business day**! 🏢"
        ]
    },
    {
        "name": "thanks",
        "keywords": ["thank", "thanks", "thank you", "thx", "ty", "cheers", "appreciate",
                     "helpful", "great", "awesome", "perfect", "excellent"],
        "responses": [
            "You're welcome! 😊 Happy to help. Is there anything else you'd like to know about GovAI Tracker?",
            "Glad I could help! 🎉 Feel free to ask if you have more questions. Together, let's make our city better! 🏙️",
            "Anytime! 🤝 That's what I'm here for. Don't hesitate to reach out if you need more help navigating GovAI Tracker!"
        ]
    },
    {
        "name": "goodbye",
        "keywords": ["bye", "goodbye", "see you", "later", "exit", "quit", "close",
                     "take care", "ttyl", "good night", "cya"],
        "responses": [
            "👋 Goodbye! Have a great day. Remember — your reports help make the city better for everyone! 🏙️",
            "Take care! 😊 Come back anytime you need help. Together we can build a better community! 🌟",
            "See you later! 👋 Don't hesitate to return if you have more questions. Stay safe! 🏛️"
        ]
    }
]

# Fallback responses when no intent matches
FALLBACK_RESPONSES = [
    "🤔 I'm not sure I understood that. Could you rephrase?\n\nI can help you with:\n• Filing complaints 📋\n• Tracking complaint status 📍\n• Understanding AI detection 🤖\n• Account registration & login 🔐\n• Live chat support 💬",
    "Hmm, I'm specialized in GovAI civic services. Try asking me:\n\n💡 *'How do I file a complaint?'*\n💡 *'What issues can I report?'*\n💡 *'How does the AI work?'*\n💡 *'How do I track my complaint?'*",
    "I didn't quite catch that! 😅 I'm best at helping with civic complaints and this platform.\n\nTry one of the quick buttons below, or ask me something like *'How do I report a broken streetlight?'* 🔦"
]


def compute_intent_score(message_lower, keywords):
    """Score how well a message matches an intent's keywords."""
    score = 0
    for kw in keywords:
        if kw in message_lower:
            # Longer keyword match = higher score
            score += len(kw.split())
    return score


def get_chatbot_reply(user_message, history):
    """Core NLP intent engine."""
    msg = user_message.lower().strip()

    # Check conversation context — what was last discussed?
    last_bot_topic = None
    if history:
        for h in reversed(history):
            if h.get('role') == 'bot':
                last_bot_topic = h.get('intent')
                break

    # Score all intents
    best_intent = None
    best_score = 0
    for intent in CHAT_INTENTS:
        score = compute_intent_score(msg, intent['keywords'])
        if score > best_score:
            best_score = score
            best_intent = intent

    # Follow-up context boosting
    FOLLOWUPS = {
        "file_complaint": ["more", "then what", "next", "after that", "what then", "step"],
        "ai_detection":   ["accuracy", "how accurate", "trained", "dataset", "classes"],
        "track_status":   ["how long", "when", "time", "duration", "take"],
    }
    if best_score == 0 and last_bot_topic:
        for topic, followup_kws in FOLLOWUPS.items():
            if last_bot_topic == topic and any(kw in msg for kw in followup_kws):
                for intent in CHAT_INTENTS:
                    if intent['name'] == topic:
                        best_intent = intent
                        best_score = 1
                        break

    # Very short/vague messages
    if len(msg.split()) <= 2 and best_score == 0:
        if any(w in msg for w in ["ok", "okay", "k", "sure", "alright", "yes", "yep", "yup", "no", "nope"]):
            return "Got it! 👍 Is there anything specific I can help you with about GovAI Tracker?", "smalltalk"

    if best_intent and best_score > 0:
        reply = random.choice(best_intent['responses'])
        return reply, best_intent['name']

    return random.choice(FALLBACK_RESPONSES), "fallback"


@app.route('/api/chatbot', methods=['POST'])
def chatbot():
    data = request.get_json()
    user_message = data.get('message', '').strip()
    history = data.get('history', [])

    if not user_message:
        return jsonify({'reply': 'Please type a message!'})

    reply_text, detected_intent = get_chatbot_reply(user_message, history)
    return jsonify({'reply': reply_text, 'intent': detected_intent})


@app.route('/logout')
def logout():
    session.clear(); return redirect(url_for('login'))

if __name__ == '__main__':
    init_db()
    port = int(os.environ.get('PORT', 5000))
    socketio.run(app, host="0.0.0.0", port=port, debug=False, use_reloader=False)
