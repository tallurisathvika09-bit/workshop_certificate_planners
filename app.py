import os
import json
# pyrefly: ignore [missing-import]
from flask import Flask, render_template, request, jsonify, send_file, session, redirect, url_for
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd
from fpdf import FPDF
from datetime import datetime
import shutil

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'certgen_dev_key_123!')

DB_FILE = 'users.json'

def load_users():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, 'r') as f:
            return json.load(f)
    return {}

def save_users(users):
    with open(DB_FILE, 'w') as f:
        json.dump(users, f, indent=4)

def get_user_folder(subfolder, workspace_id=None):
    username = session.get('username')
    ws_id = workspace_id or session.get('workspace_id')
    if not username:
        raise Exception("Not logged in")
    if not ws_id:
        ws_id = "default"
    path = os.path.join('user_workspaces', username, 'sessions', ws_id, subfolder)
    os.makedirs(path, exist_ok=True)
    return path

# Authentication Decorator
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'logged_in' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        users = load_users()
        
        # Hardcoded admin fallback for safety
        if username == 'admin' and password == 'password':
            session['logged_in'] = True
            session['username'] = 'admin'
            session['workspace_id'] = datetime.now().strftime("%Y%m%d_%H%M%S")
            
            # Migrate legacy work if exists
            user_root = os.path.join('user_workspaces', 'admin')
            legacy_folders = ['data', 'output', 'certificates']
            for folder in legacy_folders:
                old_path = os.path.join(user_root, folder)
                if os.path.exists(old_path):
                    target_dir = os.path.join(user_root, 'sessions', 'Legacy_Work', folder)
                    os.makedirs(os.path.dirname(target_dir), exist_ok=True)
                    if not os.path.exists(target_dir):
                        shutil.move(old_path, target_dir)
            
            return redirect(url_for('certificate_eligibility'))
            
        if username in users and check_password_hash(users[username], password):
            session['logged_in'] = True
            session['username'] = username
            session['workspace_id'] = datetime.now().strftime("%Y%m%d_%H%M%S")
            
            # Migrate legacy work if exists
            user_root = os.path.join('user_workspaces', username)
            legacy_folders = ['data', 'output', 'certificates']
            for folder in legacy_folders:
                old_path = os.path.join(user_root, folder)
                if os.path.exists(old_path):
                    target_dir = os.path.join(user_root, 'sessions', 'Legacy_Work', folder)
                    os.makedirs(os.path.dirname(target_dir), exist_ok=True)
                    if not os.path.exists(target_dir):
                        shutil.move(old_path, target_dir)
                        
            return redirect(url_for('certificate_eligibility'))
        else:
            return render_template('login.html', error='Invalid username or password.')
    return render_template('login.html')

@app.route('/register', methods=['POST'])
def register():
    username = request.form.get('reg_username')
    password = request.form.get('reg_password')
    users = load_users()
    
    if not password or len(password) < 6:
        return render_template('login.html', reg_error='Password must be at least 6 characters long.', show_register=True)
        
    if username in users or username == 'admin':
        return render_template('login.html', reg_error='Username already exists.', show_register=True)
        
    users[username] = generate_password_hash(password)
    save_users(users)
    return render_template('login.html', success='Registration successful! Please login with your new credentials.')

@app.route('/logout')
def logout():
    session.pop('logged_in', None)
    return redirect(url_for('login'))

@app.route('/')
def root():
    return redirect(url_for('certificate_eligibility'))

@app.route('/certificate_eligibility.md')
@login_required
def certificate_eligibility():
    return render_template('index.html')

@app.route('/api/attendance', methods=['GET'])
@login_required
def get_attendance():
    try:
        df = pd.read_csv(os.path.join(get_user_folder('data'), 'attendance.csv'))
        return jsonify(df.to_dict(orient='records'))
    except FileNotFoundError:
        return jsonify([])

@app.route('/api/upload/attendance', methods=['POST'])
@login_required
def upload_attendance():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    if file and file.filename.endswith('.csv'):
        filepath = os.path.join(get_user_folder('data'), 'attendance.csv')
        file.save(filepath)
        return jsonify({'message': 'Attendance uploaded successfully'})
    return jsonify({'error': 'Invalid file type'}), 400

@app.route('/api/marks', methods=['GET'])
@login_required
def get_marks():
    try:
        df = pd.read_csv(os.path.join(get_user_folder('data'), 'score.csv'))
        return jsonify(df.to_dict(orient='records'))
    except FileNotFoundError:
        return jsonify([])

@app.route('/api/upload/marks', methods=['POST'])
@login_required
def upload_marks():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    if file and file.filename.endswith('.csv'):
        filepath = os.path.join(get_user_folder('data'), 'score.csv')
        file.save(filepath)
        return jsonify({'message': 'Marks uploaded successfully'})
    return jsonify({'error': 'Invalid file type'}), 400

@app.route('/api/dashboard-stats', methods=['GET'])
@login_required
def dashboard_stats():
    stats = {
        'total_participants': 0,
        'eligible': 0,
        'ineligible': 0,
        'avg_attendance': 0,
        'avg_marks': 0,
        'top_performers': [],
        'score_distribution': {'labels': ['0-50', '51-70', '71-90', '91-100'], 'data': [0, 0, 0, 0]},
        'attendance_trends': {'labels': [], 'data': []}
    }
    
    try:
        att_df = pd.read_csv(os.path.join(get_user_folder('data'), 'attendance.csv'))
        stats['total_participants'] = len(att_df)
        stats['avg_attendance'] = round(att_df['AttendancePercentage'].mean(), 2)
        stats['attendance_trends']['labels'] = att_df['Name'].tolist()
        stats['attendance_trends']['data'] = att_df['AttendancePercentage'].tolist()
    except FileNotFoundError:
        pass
        
    try:
        score_df = pd.read_csv(os.path.join(get_user_folder('data'), 'score.csv'))
        stats['avg_marks'] = round(score_df['Total'].mean(), 2)
        top_performers = score_df.nlargest(3, 'Total')[['Name', 'Total']].to_dict(orient='records')
        stats['top_performers'] = top_performers
        
        # Score Distribution
        bins = [0, 50, 70, 90, 100]
        labels = ['0-50', '51-70', '71-90', '91-100']
        # include_lowest=True ensures 0 is included
        dist = pd.cut(score_df['Total'], bins=bins, labels=labels, include_lowest=True).value_counts().reindex(labels, fill_value=0)
        stats['score_distribution']['labels'] = dist.index.tolist()
        stats['score_distribution']['data'] = dist.values.tolist()
    except FileNotFoundError:
        pass
        
    try:
        eligible_df = pd.read_csv(os.path.join(get_user_folder('output'), 'eligible_students.csv'))
        stats['eligible'] = len(eligible_df)
        stats['ineligible'] = stats['total_participants'] - stats['eligible']
    except FileNotFoundError:
        pass
        
    return jsonify(stats)

@app.route('/api/process-eligibility', methods=['POST'])
@login_required
def process_eligibility():
    try:
        data = request.json or {}
        min_attendance = float(data.get('min_attendance', 75))
        min_score = float(data.get('min_score', 50))

        att_df = pd.read_csv(os.path.join(get_user_folder('data'), 'attendance.csv'))
        score_df = pd.read_csv(os.path.join(get_user_folder('data'), 'score.csv'))
        
        # Merge on Name and Email
        df = pd.merge(att_df, score_df, on=['Name', 'Email'])
        
        # Rules: Dynamic
        eligible = df[(df['AttendancePercentage'] >= min_attendance) & (df['Total'] >= min_score)]
        ineligible = df[(df['AttendancePercentage'] < min_attendance) | (df['Total'] < min_score)]
        
        # Identify reasons for ineligibility
        def get_reason(row):
            reasons = []
            if row['AttendancePercentage'] < min_attendance:
                reasons.append(f'Low Attendance (<{min_attendance}%)')
            if row['Total'] < min_score:
                reasons.append(f'Low Marks (<{min_score})')
            return ', '.join(reasons)
            
        ineligible_reasons = ineligible.copy()
        if not ineligible_reasons.empty:
            ineligible_reasons['Reason'] = ineligible_reasons.apply(get_reason, axis=1)
        
        # Save CSVs
        eligible.to_csv(os.path.join(get_user_folder('output'), 'eligible_students.csv'), index=False)
        if not ineligible_reasons.empty:
            ineligible_reasons[['Name', 'Email', 'Reason']].to_csv(os.path.join(get_user_folder('output'), 'ineligible_students.csv'), index=False)
        else:
            pd.DataFrame(columns=['Name', 'Email', 'Reason']).to_csv(os.path.join(get_user_folder('output'), 'ineligible_students.csv'), index=False)
        
        # Generate Markdown Report
        md_content = "# Workshop Certificate Eligibility Report\n\n"
        md_content += "## Eligible Participants\n"
        md_content += "| Name | Email | Attendance | Score |\n"
        md_content += "|------|------|------|------|\n"
        for _, row in eligible.iterrows():
            md_content += f"| {row['Name']} | {row['Email']} | {row['AttendancePercentage']}% | {row['Total']} |\n"
            
        md_content += "\n## Not Eligible Participants\n"
        md_content += "| Name | Reason |\n"
        md_content += "|------|------|\n"
        if not ineligible_reasons.empty:
            for _, row in ineligible_reasons.iterrows():
                md_content += f"| {row['Name']} | {row['Reason']} |\n"
                
        with open(os.path.join(get_user_folder('output'), 'certificate_eligibility.md'), 'w') as f:
            f.write(md_content)
            
        return jsonify({
            'message': 'Eligibility processed successfully',
            'eligible_count': len(eligible),
            'ineligible_count': len(ineligible),
            'eligible_students': eligible[['Name', 'Email', 'AttendancePercentage', 'Total']].to_dict(orient='records'),
            'ineligible_students': ineligible_reasons[['Name', 'Email', 'Reason']].to_dict(orient='records') if not ineligible_reasons.empty else []
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/generate-certificates', methods=['POST'])
@login_required
def generate_certificates():
    try:
        eligible_df = pd.read_csv(os.path.join(get_user_folder('output'), 'eligible_students.csv'))
        
        for _, row in eligible_df.iterrows():
            pdf = FPDF(orientation='L', unit='mm', format='A4')
            pdf.add_page()
            
            # Premium Certificate Design
            # Background Color
            pdf.set_fill_color(255, 255, 255)
            pdf.rect(0, 0, 297, 210, 'F')
            
            # Outer border (Slate)
            pdf.set_draw_color(30, 41, 59) 
            pdf.set_line_width(3)
            pdf.rect(10, 10, 277, 190)
            
            # Inner decorative border (Gold)
            pdf.set_draw_color(212, 175, 55) 
            pdf.set_line_width(1)
            pdf.rect(13, 13, 271, 184)
            
            # Title
            pdf.ln(25)
            pdf.set_font("Times", "B", 40)
            pdf.set_text_color(30, 41, 59)
            pdf.cell(0, 20, "CERTIFICATE OF COMPLETION", ln=True, align='C')
            
            # Subtitle
            pdf.ln(5)
            pdf.set_font("Arial", "", 16)
            pdf.set_text_color(100, 116, 139)
            pdf.cell(0, 10, "THIS PRESTIGIOUS AWARD IS GRANTED TO", ln=True, align='C')
            
            # Name
            pdf.ln(10)
            pdf.set_font("Times", "BI", 48)
            pdf.set_text_color(212, 175, 55) # Gold
            pdf.cell(0, 25, row['Name'].upper(), ln=True, align='C')
            
            # Body text
            pdf.ln(10)
            pdf.set_font("Arial", "", 14)
            pdf.set_text_color(30, 41, 59)
            pdf.cell(0, 8, "For successfully completing the comprehensive professional program on", ln=True, align='C')
            pdf.ln(2)
            pdf.set_font("Arial", "B", 18)
            pdf.cell(0, 10, "Full-Stack Workshop & Certification", ln=True, align='C')
            
            # Achievement stats
            pdf.ln(5)
            pdf.set_font("Arial", "I", 12)
            pdf.set_text_color(100, 116, 139)
            pdf.cell(0, 10, f"Performance Grade: {row['Total']}%   |   Attendance: {row['AttendancePercentage']}%", ln=True, align='C')
            
            # Signature Section
            pdf.ln(20)
            y_pos = pdf.get_y()
            
            # Left Signature (Director)
            pdf.set_draw_color(212, 175, 55)
            pdf.line(50, y_pos+15, 110, y_pos+15)
            pdf.set_y(y_pos + 17)
            pdf.set_x(50)
            pdf.set_font("Arial", "B", 12)
            pdf.set_text_color(30, 41, 59)
            pdf.cell(60, 5, "Workshop Director", align='C')
            
            # Right Signature (Coordinator)
            pdf.line(187, y_pos+15, 247, y_pos+15)
            pdf.set_y(y_pos + 17)
            pdf.set_x(187)
            pdf.cell(60, 5, "Academic Coordinator", align='C')
            
            # Decorative Seal (Gold Circle)
            pdf.set_draw_color(212, 175, 55)
            pdf.set_line_width(1)
            pdf.ellipse(138, y_pos+5, 20, 20)
            pdf.set_font("Times", "B", 10)
            pdf.set_y(y_pos + 12)
            pdf.set_x(138)
            pdf.cell(20, 5, "OFFICIAL", align='C')
            
            # Certificate ID
            cert_id = f"WS-{session.get('workspace_id')[:8]}-{abs(hash(row['Name'])) % 10000:04d}"
            pdf.set_font("Arial", "", 8)
            pdf.set_text_color(148, 163, 184)
            pdf.set_y(192)
            pdf.set_x(10)
            pdf.cell(0, 5, f"Verify authenticity at: certgen.verified/{cert_id}", align='C')
            pdf.set_x(187)
            pdf.set_font("Arial", "", 12)
            pdf.cell(60, 5, "Program Director", align='C')
            pdf.set_y(y_pos)
            pdf.set_x(187)
            pdf.set_font("Times", "I", 18)
            pdf.cell(60, 8, "CertGen Admin", align='C')
            
            filename = f"{row['Name'].replace(' ', '_')}_certificate.pdf"
            pdf.output(os.path.join(get_user_folder('certificates'), filename))
            
        return jsonify({'message': f'Generated {len(eligible_df)} certificates successfully'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/certificates', methods=['GET'])
@login_required
def get_certificates():
    try:
        files = os.listdir(get_user_folder('certificates'))
        certs = [f for f in files if f.endswith('.pdf')]
        return jsonify(certs)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/download/<filename>', methods=['GET'])
@login_required
def download_file(filename):
    if filename == 'eligible_students.csv':
        return send_file(os.path.join(get_user_folder('output'), filename), as_attachment=False)
    elif filename == 'ineligible_students.csv':
        return send_file(os.path.join(get_user_folder('output'), filename), as_attachment=False)
    elif filename == 'certificate_eligibility.md':
        return send_file(os.path.join(get_user_folder('output'), filename), as_attachment=False)
    elif filename.endswith('_certificate.pdf'):
        return send_file(os.path.join(get_user_folder('certificates'), filename), as_attachment=False)
    else:
        return jsonify({'error': 'File not found'}), 404

@app.route('/api/history', methods=['GET'])
@login_required
def get_history():
    username = session.get('username')
    current_ws = session.get('workspace_id')
    base_path = os.path.join('user_workspaces', username, 'sessions')
    if not os.path.exists(base_path):
        return jsonify([])
    
    history = []
    for ws_id in sorted(os.listdir(base_path), reverse=True):
        # Don't show current active session in history table if it's empty
        ws_path = os.path.join(base_path, ws_id)
        cert_path = os.path.join(ws_path, 'certificates')
        
        cert_count = 0
        if os.path.exists(cert_path):
            cert_count = len([f for f in os.listdir(cert_path) if f.endswith('.pdf')])
            
        # Format the timestamp for display
        try:
            if ws_id == "Legacy_Work":
                formatted_date = "Legacy Work (Pre-Update)"
            else:
                dt = datetime.strptime(ws_id, "%Y%m%d_%H%M%S")
                formatted_date = dt.strftime("%b %d, %Y - %I:%M %p")
        except:
            formatted_date = ws_id
            
        history.append({
            'id': ws_id,
            'date': formatted_date,
            'certificates': cert_count,
            'is_current': ws_id == current_ws
        })
    return jsonify(history)

@app.route('/api/history/<workspace_id>/certificates', methods=['GET'])
@login_required
def get_history_certificates(workspace_id):
    try:
        cert_folder = get_user_folder('certificates', workspace_id=workspace_id)
        files = os.listdir(cert_folder)
        certs = [f for f in files if f.endswith('.pdf')]
        return jsonify(certs)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/download/<workspace_id>/<filename>', methods=['GET'])
@login_required
def download_history_file(workspace_id, filename):
    if filename.endswith('_certificate.pdf'):
        path = os.path.join(get_user_folder('certificates', workspace_id=workspace_id), filename)
        return send_file(path, as_attachment=False)
    return jsonify({'error': 'Unauthorized access'}), 403

if __name__ == '__main__':
    app.run(debug=True)
