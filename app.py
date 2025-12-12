from flask import Flask, render_template, request, redirect, session, g, jsonify, url_for
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import os
import re
import json
from datetime import datetime
from functools import wraps

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET", "replace_this_with_strong_secret")
DATABASE = "flask.db"
UPLOAD_FOLDER = "static/uploads"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}

# Create upload folder if it doesn't exist
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ------------------ DATABASE CONNECTION ------------------
def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, "_database", None)
    if db:
        db.close()

# ------------------ INITIALIZATION ------------------
def init_db():
    with app.app_context():
        db = get_db()
        cur = db.cursor()
        cur.execute('''
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT UNIQUE,
                email TEXT UNIQUE,
                password TEXT,
                is_admin INTEGER DEFAULT 0
            )
        ''')
        
        # Add missing columns if they don't exist (for existing databases)
        try:
            cur.execute("PRAGMA table_info(users)")
            columns = [row[1] for row in cur.fetchall()]
            
            if 'email' not in columns:
                cur.execute("ALTER TABLE users ADD COLUMN email TEXT")
            if 'student_id_number' not in columns:
                cur.execute("ALTER TABLE users ADD COLUMN student_id_number TEXT")
        except sqlite3.OperationalError:
            pass  # Column already exists or table doesn't exist yet
        
        # Create candidates table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidates(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                course TEXT,
                year_level TEXT,
                achievements TEXT,
                photo_path TEXT,
                election_type TEXT,
                position TEXT,
                party TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_active INTEGER DEFAULT 1
            )
        ''')
        
        # Add missing columns to candidates table if they don't exist (for existing databases)
        try:
            cur.execute("PRAGMA table_info(candidates)")
            columns = [row[1] for row in cur.fetchall()]
            
            columns_to_add = {
                'course': 'TEXT',
                'year_level': 'TEXT',
                'achievements': 'TEXT',
                'photo_path': 'TEXT',
                'election_type': 'TEXT',
                'position': 'TEXT',
                'party': 'TEXT',
                'created_at': 'TIMESTAMP DEFAULT CURRENT_TIMESTAMP',
                'is_active': 'INTEGER DEFAULT 1'
            }
            
            for col_name, col_type in columns_to_add.items():
                if col_name not in columns:
                    try:
                        cur.execute(f"ALTER TABLE candidates ADD COLUMN {col_name} {col_type}")
                    except sqlite3.OperationalError:
                        pass  # Column might already exist or error adding
        except sqlite3.OperationalError:
            pass  # Table doesn't exist yet
        
        # Force migration - ensure all columns exist after table creation
        try:
            cur.execute("PRAGMA table_info(candidates)")
            existing_cols = [row[1] for row in cur.fetchall()]
            
            required_cols = {
                'is_active': 'INTEGER DEFAULT 1',
                'position': 'TEXT',
                'course': 'TEXT',
                'year_level': 'TEXT',
                'achievements': 'TEXT',
                'photo_path': 'TEXT',
                'election_type': 'TEXT',
                'party': 'TEXT',
                'created_at': 'TIMESTAMP DEFAULT CURRENT_TIMESTAMP'
            }
            
            for col_name, col_def in required_cols.items():
                if col_name not in existing_cols:
                    try:
                        cur.execute(f"ALTER TABLE candidates ADD COLUMN {col_name} {col_def}")
                        print(f"Added column {col_name} to candidates table")
                    except sqlite3.OperationalError:
                        pass
            
            db.commit()
        except sqlite3.OperationalError:
            pass
        
        # Create elections table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS elections(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                election_type TEXT NOT NULL,
                start_date DATE,
                end_date DATE,
                start_datetime DATETIME,
                end_datetime DATETIME,
                announcement_date DATE,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Migrate elections table - add datetime columns if they don't exist
        try:
            cur.execute("PRAGMA table_info(elections)")
            columns = [row[1] for row in cur.fetchall()]
            
            if 'start_datetime' not in columns:
                cur.execute("ALTER TABLE elections ADD COLUMN start_datetime DATETIME")
            if 'end_datetime' not in columns:
                cur.execute("ALTER TABLE elections ADD COLUMN end_datetime DATETIME")
        except sqlite3.OperationalError:
            pass
        
        # Create votes table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS votes(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                candidate_id INTEGER NOT NULL,
                position TEXT NOT NULL,
                election_type TEXT NOT NULL,
                voted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (candidate_id) REFERENCES candidates(id)
            )
        ''')
        
        # Migrate votes table - add missing columns
        try:
            cur.execute("PRAGMA table_info(votes)")
            existing_cols = [row[1] for row in cur.fetchall()]
            
            # Add columns as nullable (SQLite doesn't easily support adding NOT NULL columns)
            required_cols = {
                'position': 'TEXT',
                'election_type': 'TEXT',
                'voted_at': 'TIMESTAMP DEFAULT CURRENT_TIMESTAMP'
            }
            
            for col_name, col_def in required_cols.items():
                if col_name not in existing_cols:
                    try:
                        cur.execute(f"ALTER TABLE votes ADD COLUMN {col_name} {col_def}")
                        # Update any existing NULL values with defaults
                        if col_name == 'position':
                            cur.execute("UPDATE votes SET position = 'General' WHERE position IS NULL")
                        elif col_name == 'election_type':
                            cur.execute("UPDATE votes SET election_type = 'usg' WHERE election_type IS NULL")
                        print(f"Added column {col_name} to votes table")
                    except sqlite3.OperationalError as e:
                        print(f"Error adding {col_name} to votes: {e}")
                        pass
        except sqlite3.OperationalError:
            pass
        
        db.commit()
        
        # Create default admin user if it doesn't exist
        admin_user = cur.execute("SELECT * FROM users WHERE student_id = ?", ("admin",)).fetchone()
        if not admin_user:
            admin_password = generate_password_hash("admin123")
            try:
                cur.execute(
                    "INSERT INTO users (student_id, email, password, is_admin) VALUES (?, ?, ?, ?)",
                    ("admin", "admin@gmail.com", admin_password, 1)
                )
                db.commit()
                print("✓ Admin user created successfully: admin / admin123")
            except sqlite3.IntegrityError as e:
                print(f"Admin user already exists or error: {e}")
                pass  # Admin already exists

# ------------------ HELPERS ------------------
def is_logged_in():
    """Check if user is logged in"""
    return "user_id" in session

def is_admin():
    """Check if current user is an admin"""
    return session.get("is_admin", 0) == 1

def require_login(f):
    """Decorator to require login"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not is_logged_in():
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated_function

def require_admin(f):
    """Decorator to require admin access"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not is_logged_in() or not is_admin():
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated_function

def is_valid_email(email):
    """Validate email format"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def validate_password(password):
    """Validate password strength"""
    if len(password) < 6:
        return False, "Password must be at least 6 characters long"
    return True, ""

def allowed_file(filename):
    """Check if file extension is allowed"""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def row_to_dict(row):
    """Convert sqlite3.Row to dictionary"""
    if row is None:
        return None
    return dict(row)

# ------------------ ROUTES ------------------
@app.route("/")
def index():
    """Public landing page"""
    return render_template("index.html")

@app.route("/login")
def login_page():
    """Login/Signup page"""
    # If already logged in, redirect to appropriate dashboard
    if is_logged_in():
        if is_admin():
            return redirect(url_for("admin_management"))
        else:
            return redirect(url_for("candidates"))
    return render_template("auth.html")

# ------------------ SIGNUP ------------------
@app.route("/signup", methods=["POST"])
def signup():
    student_id = request.form.get("student_id", "").strip()
    email = request.form.get("email", "").strip()
    password = request.form.get("password", "").strip()
    confirm_password = request.form.get("confirm_password", "").strip()
    
    # Validation
    if not student_id or not email or not password:
        return jsonify({"success": False, "message": "All fields are required."})
    
    if not is_valid_email(email):
        return jsonify({"success": False, "message": "Please enter a valid email address."})

    is_valid, error_msg = validate_password(password)
    if not is_valid:
        return jsonify({"success": False, "message": error_msg})
    
    if password != confirm_password:
        return jsonify({"success": False, "message": "Passwords do not match."})
    
    hashed_pw = generate_password_hash(password)
    db = get_db()
    
    try:
        # Check if student_id_number already exists
        existing = db.execute("SELECT id FROM users WHERE student_id_number = ?", (student_id_number,)).fetchone()
        if existing:
            return jsonify({"success": False, "message": "Student ID number already registered."})
        
        db.execute("INSERT INTO users (student_id, student_id_number, email, password, is_admin) VALUES (?, ?, ?, ?, 0)",
                   (student_id,     email, hashed_pw))
        db.commit()
    except sqlite3.IntegrityError as e:
        error_msg = str(e)
        if "student_id" in error_msg.lower():
            return jsonify({"success": False, "message": "Username already exists."})
        elif "email" in error_msg.lower():
            return jsonify({"success": False, "message": "Email already registered."})
        return jsonify({"success": False, "message": "Registration failed. Username or email already exists."})

    return jsonify({"success": True, "message": "Signup successful! Please login."})

# ------------------ LOGIN ------------------
@app.route("/login", methods=["POST"])
def login():
    student_id = request.form.get("student_id", "").strip()
    student_id_number = request.form.get("student_id_number", "").strip()
    password = request.form.get("password", "").strip()

    if not student_id or not student_id_number or not password:
        return jsonify({"success": False, "message": "Username, Student ID Number, and password are required."})

    db = get_db()
    user = db.execute("SELECT * FROM users WHERE student_id = ?", (student_id,)).fetchone()

    if not user:
        return jsonify({"success": False, "message": "Invalid username or password."})

    # Verify student ID number matches
    try:
        if user.get("student_id_number") and user["student_id_number"] != student_id_number:
            return jsonify({"success": False, "message": "Invalid Student ID Number."})
    except (KeyError, TypeError):
        # If student_id_number column doesn't exist or is None, allow login for backward compatibility
        pass

    if not check_password_hash(user["password"], password):
        return jsonify({"success": False, "message": "Invalid username or password."})

    # Set session data
    session["user_id"] = user["id"]
    session["student_id"] = user["student_id"]
    # Handle email column (may not exist in older databases)
    try:
        session["email"] = user["email"] or ""
    except (KeyError, IndexError):
        session["email"] = ""
    session["is_admin"] = 1 if user["is_admin"] == 1 else 0

    # Redirect based on user type
    if user["is_admin"] == 1:
        return jsonify({"success": True, "message": "Admin login successful!", "redirect": "/admin_management"})
    else:
        return jsonify({"success": True, "message": "Login successful!", "redirect": "/candidates"})

# ------------------ DASHBOARDS ------------------
@app.route("/candidates")
@require_login
def candidates():
    # Only regular users can access candidates page
    if is_admin():
        return redirect(url_for("admin_management"))
    return render_template("candidates.html", student_id=session.get("student_id"))

# ------------------ USER API ENDPOINTS ------------------

@app.route("/api/candidates")
@require_login
def get_candidates_for_voting():
    """Get candidates grouped by position for voting page"""
    try:
        election_type = request.args.get("election_type", "")
        
        db = get_db()
        cur = db.cursor()
        
        # Check which columns exist
        cur.execute("PRAGMA table_info(candidates)")
        columns = [row[1] for row in cur.fetchall()]
        
        # Build SELECT clause based on available columns
        select_fields = ["id", "name"]
        if "course" in columns:
            select_fields.append("course")
        if "year_level" in columns:
            select_fields.append("year_level")
        if "achievements" in columns:
            select_fields.append("achievements")
        if "photo_path" in columns:
            select_fields.append("photo_path")
        if "election_type" in columns:
            select_fields.append("election_type")
        if "position" in columns:
            select_fields.append("position")
        if "party" in columns:
            select_fields.append("party")
        
        query = f"SELECT {', '.join(select_fields)} FROM candidates"
        params = []
        
        # Add WHERE clause if is_active exists
        if "is_active" in columns:
            query += " WHERE is_active = 1"
            if election_type and "election_type" in columns:
                query += " AND election_type = ?"
                params.append(election_type)
        elif election_type and "election_type" in columns:
            query += " WHERE election_type = ?"
            params.append(election_type)
        
        if "position" in columns:
            query += " ORDER BY position, name"
        else:
            query += " ORDER BY name"
        
        candidates = cur.execute(query, params).fetchall()
        candidates_list = [dict(row) for row in candidates]
        
        # Group by position
        grouped = {}
        for candidate in candidates_list:
            position = candidate.get("position") or "General"
            if position not in grouped:
                grouped[position] = []
            grouped[position].append(candidate)
        
        return jsonify({"success": True, "candidates": grouped})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/vote", methods=["POST"])
@require_login
def submit_vote():
    """Submit votes for candidates"""
    if is_admin():
        return jsonify({"success": False, "message": "Admins cannot vote"})
    
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"success": False, "message": "User not logged in"})
    
    # Check voting time before processing
    from datetime import datetime
    db = get_db()
    cur = db.cursor()
    
    election = cur.execute("""
        SELECT end_datetime, end_date
        FROM elections 
        WHERE is_active = 1 
        ORDER BY created_at DESC 
        LIMIT 1
    """).fetchone()
    
    if election:
        now = datetime.now()
        voting_ended = False
        
        # Check end_datetime first (more precise)
        if election["end_datetime"]:
            try:
                end_time = datetime.strptime(election["end_datetime"], "%Y-%m-%d %H:%M:%S")
                if now > end_time:
                    voting_ended = True
                    return jsonify({
                        "success": False, 
                        "message": f"Voting has ended. The election closed on {end_time.strftime('%B %d, %Y at %I:%M %p')}. Your vote cannot be submitted.",
                        "voting_ended": True
                    })
            except:
                pass
        
        # Fallback to end_date if end_datetime is not available
        if not voting_ended and election["end_date"]:
            try:
                end_date = datetime.strptime(election["end_date"], "%Y-%m-%d")
                if now.date() > end_date.date():
                    voting_ended = True
                    return jsonify({
                        "success": False, 
                        "message": f"Voting has ended. The election closed on {end_date.strftime('%B %d, %Y')}. Your vote cannot be submitted.",
                        "voting_ended": True
                    })
            except:
                pass
    
    data = request.get_json()
    votes = data.get("votes", {})
    
    if not votes:
        return jsonify({"success": False, "message": "No votes submitted"})
    
    # Check if user has already voted
    existing_votes = cur.execute(
        "SELECT COUNT(*) FROM votes WHERE user_id = ?", (user_id,)
    ).fetchone()[0]
    
    if existing_votes > 0:
        return jsonify({"success": False, "message": "You have already voted"})
    
    try:
        votes_to_insert = []
        
        # Process single position votes
        for position, vote_data in votes.items():
            if position == "Senators":
                # Handle multiple senator votes
                if isinstance(vote_data, list):
                    for senator_vote in vote_data:
                        if senator_vote and senator_vote.get("candidate_id"):
                            candidate_id = senator_vote["candidate_id"]
                            election_type = senator_vote.get("election_type") or "usg"
                            votes_to_insert.append((user_id, candidate_id, position, election_type))
            else:
                # Handle single position vote (skip abstain votes - they don't have candidate_id)
                if vote_data and vote_data.get("candidate_id") and vote_data.get("name") != "Abstain":
                    candidate_id = vote_data["candidate_id"]
                    election_type = vote_data.get("election_type") or "usg"
                    votes_to_insert.append((user_id, candidate_id, position, election_type))
        
        if not votes_to_insert:
            return jsonify({"success": False, "message": "No valid votes to submit"})
        
        # Check if position and election_type columns exist
        cur.execute("PRAGMA table_info(votes)")
        vote_columns = [row[1] for row in cur.fetchall()]
        
        # Insert all votes - handle missing columns gracefully
        if "position" in vote_columns and "election_type" in vote_columns:
            # Full insert with all columns
            cur.executemany(
                "INSERT INTO votes (user_id, candidate_id, position, election_type) VALUES (?, ?, ?, ?)",
                votes_to_insert
            )
        elif "position" in vote_columns:
            # Only position column exists
            cur.executemany(
                "INSERT INTO votes (user_id, candidate_id, position) VALUES (?, ?, ?)",
                [(v[0], v[1], v[2]) for v in votes_to_insert]
            )
        else:
            # Neither column exists - use basic insert (fallback for very old databases)
            cur.executemany(
                "INSERT INTO votes (user_id, candidate_id) VALUES (?, ?)",
                [(v[0], v[1]) for v in votes_to_insert]
            )
        db.commit()
        
        print(f"Successfully submitted {len(votes_to_insert)} votes for user {user_id}")
        return jsonify({"success": True, "message": "Votes submitted successfully"})
    except Exception as e:
        db.rollback()
        import traceback
        error_details = traceback.format_exc()
        print(f"Vote submission error: {error_details}")
        return jsonify({"success": False, "message": f"Error submitting votes: {str(e)}"}), 500

@app.route("/api/user/vote-status")
@require_login
def get_vote_status():
    """Check if user has already voted"""
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"success": False, "has_voted": False})
    
    db = get_db()
    cur = db.cursor()
    vote_count = cur.execute(
        "SELECT COUNT(*) FROM votes WHERE user_id = ?", (user_id,)
    ).fetchone()[0]
    
    return jsonify({"success": True, "has_voted": vote_count > 0})

@app.route("/api/user/statistics")
@require_login
def get_voting_statistics():
    """Get real-time voting statistics for regular users"""
    try:
        db = get_db()
        cur = db.cursor()
        
        # Check which columns exist
        cur.execute("PRAGMA table_info(candidates)")
        columns = [row[1] for row in cur.fetchall()]
        
        # Build SELECT clause
        select_fields = ["c.id", "c.name", "COUNT(v.id) as vote_count"]
        group_fields = ["c.id", "c.name"]
        
        if "position" in columns:
            select_fields.insert(2, "c.position")
            group_fields.append("c.position")
        if "party" in columns:
            select_fields.insert(-1, "c.party")
            group_fields.append("c.party")
        if "photo_path" in columns:
            select_fields.insert(-1, "c.photo_path")
            # Don't add to group_fields as it's not needed for grouping
        
        query = f"""
            SELECT {', '.join(select_fields)}
            FROM candidates c
            LEFT JOIN votes v ON c.id = v.candidate_id
        """
        params = []
        
        # Add WHERE clause
        where_clauses = []
        if "is_active" in columns:
            where_clauses.append("c.is_active = 1")
        
        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)
        
        query += f" GROUP BY {', '.join(group_fields)} ORDER BY c.position, vote_count DESC, c.name"
        
        results = cur.execute(query, params).fetchall()
        results_list = [dict(row) for row in results]
        
        # Group by position and get top candidates
        grouped = {}
        position_totals = {}
        
        for result in results_list:
            position = result.get("position") or "General"
            if position not in grouped:
                grouped[position] = []
            grouped[position].append(result)
            position_totals[position] = position_totals.get(position, 0) + (result.get("vote_count") or 0)
        
        # Get total votes
        total_votes = cur.execute("SELECT COUNT(*) FROM votes").fetchone()[0]
        
        # Get leading candidates (top 3 per position)
        leading_candidates = {}
        winners = {}  # Winners (top candidate per position)
        
        for position, candidates in grouped.items():
            sorted_candidates = sorted(candidates, key=lambda x: x.get("vote_count", 0), reverse=True)
            leading_candidates[position] = sorted_candidates[:3]  # Top 3
            
            # Determine winner (candidate with highest votes, must have at least 1 vote)
            if sorted_candidates and sorted_candidates[0].get("vote_count", 0) > 0:
                winners[position] = sorted_candidates[0]
        
        return jsonify({
            "success": True,
            "statistics": {
                "total_votes": total_votes,
                "leading_candidates": leading_candidates,
                "winners": winners,
                "position_totals": position_totals,
                "by_position": grouped
            }
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/election-schedule")
def get_election_schedule():
    """Get election schedule for public display"""
    try:
        db = get_db()
        cur = db.cursor()
        
        # Get active election
        election = cur.execute("""
            SELECT election_type, start_datetime, end_datetime, start_date, end_date
            FROM elections 
            WHERE is_active = 1 
            ORDER BY created_at DESC 
            LIMIT 1
        """).fetchone()
        
        if election:
            return jsonify({
                "success": True,
                "election": {
                    "election_type": election["election_type"],
                    "start_datetime": election["start_datetime"],
                    "end_datetime": election["end_datetime"],
                    "start_date": election["start_date"],
                    "end_date": election["end_date"]
                }
            })
        else:
            return jsonify({
                "success": True,
                "election": None
            })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/check-voting-time")
@require_login
def check_voting_time():
    """Check if current time is within voting period"""
    try:
        from datetime import datetime
        db = get_db()
        cur = db.cursor()
        
        # Get active election
        election = cur.execute("""
            SELECT end_datetime, end_date
            FROM elections 
            WHERE is_active = 1 
            ORDER BY created_at DESC 
            LIMIT 1
        """).fetchone()
        
        if not election:
            return jsonify({
                "success": True,
                "can_vote": True,
                "message": "No active election found"
            })
        
        now = datetime.now()
        can_vote = True
        message = ""
        
        # Check end_datetime first (more precise)
        if election["end_datetime"]:
            try:
                end_time = datetime.strptime(election["end_datetime"], "%Y-%m-%d %H:%M:%S")
                if now > end_time:
                    can_vote = False
                    message = f"Voting has ended. The election closed on {end_time.strftime('%B %d, %Y at %I:%M %p')}"
            except:
                pass
        
        # Fallback to end_date if end_datetime is not available
        if can_vote and election["end_date"]:
            try:
                end_date = datetime.strptime(election["end_date"], "%Y-%m-%d")
                if now.date() > end_date.date():
                    can_vote = False
                    message = f"Voting has ended. The election closed on {end_date.strftime('%B %d, %Y')}"
            except:
                pass
        
        return jsonify({
            "success": True,
            "can_vote": can_vote,
            "message": message,
            "current_time": now.strftime("%Y-%m-%d %H:%M:%S")
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/admin_management")
@require_admin
def admin_management():
    return render_template("admin_management.html", admin_id=session.get("student_id"))

# ------------------ ADMIN API ENDPOINTS ------------------

@app.route("/api/admin/stats")
@require_admin
def get_admin_stats():
    """Get dashboard statistics"""
    try:
        db = get_db()
        cur = db.cursor()
        
        # Get counts - handle missing is_active column gracefully
        try:
            total_candidates = cur.execute("SELECT COUNT(*) FROM candidates WHERE is_active = 1").fetchone()[0]
        except sqlite3.OperationalError:
            total_candidates = cur.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        
        total_users = cur.execute("SELECT COUNT(*) FROM users WHERE is_admin = 0").fetchone()[0]
        total_votes = cur.execute("SELECT COUNT(*) FROM votes").fetchone()[0]
        
        try:
            active_elections = cur.execute("SELECT COUNT(*) FROM elections WHERE is_active = 1").fetchone()[0]
        except sqlite3.OperationalError:
            active_elections = cur.execute("SELECT COUNT(*) FROM elections").fetchone()[0]
        
        return jsonify({
            "success": True,
            "stats": {
                "total_candidates": total_candidates,
                "total_users": total_users,
                "total_votes": total_votes,
                "active_elections": active_elections
            }
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/admin/candidates")
@require_admin
def get_candidates():
    """Get all candidates"""
    try:
        db = get_db()
        cur = db.cursor()
        
        # Try with is_active filter, fallback if column doesn't exist
        try:
            candidates = cur.execute("""
                SELECT * FROM candidates 
                WHERE is_active = 1 
                ORDER BY created_at DESC
            """).fetchall()
        except sqlite3.OperationalError:
            candidates = cur.execute("""
                SELECT * FROM candidates 
                ORDER BY id DESC
            """).fetchall()
        
        candidates_list = [dict(row) for row in candidates]
        return jsonify({"success": True, "candidates": candidates_list})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route("/api/admin/candidates", methods=["POST"])
@require_admin
def add_candidate():
    """Add a new candidate"""
    try:
        name = request.form.get("name", "").strip()
        course = request.form.get("course", "").strip()
        year_level = request.form.get("year_level", "").strip()
        achievements = request.form.get("achievements", "").strip()
        election_type = request.form.get("election_type", "").strip()
        position = request.form.get("position", "").strip()
        party = request.form.get("party", "").strip()
        
        if not name:
            return jsonify({"success": False, "message": "Candidate name is required"})
        
        # Handle file upload
        photo_path = None
        if "photo" in request.files:
            file = request.files["photo"]
            if file and file.filename and allowed_file(file.filename):
                filename = secure_filename(f"{name}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{file.filename}")
                filepath = os.path.join(UPLOAD_FOLDER, filename)
                file.save(filepath)
                photo_path = f"/static/uploads/{filename}"
        
        db = get_db()
        cur = db.cursor()
        cur.execute("""
            INSERT INTO candidates (name, course, year_level, achievements, photo_path, election_type, position, party)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (name, course, year_level, achievements, photo_path, election_type, position, party))
        db.commit()
        
        return jsonify({"success": True, "message": "Candidate added successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": f"Error: {str(e)}"})

@app.route("/api/admin/candidates/<int:candidate_id>", methods=["PUT"])
@require_admin
def update_candidate(candidate_id):
    """Update a candidate"""
    try:
        data = request.get_json()
        db = get_db()
        cur = db.cursor()
        
        # Build update query dynamically
        updates = []
        values = []
        fields = ["name", "course", "year_level", "achievements", "election_type", "position", "party"]
        
        for field in fields:
            if field in data:
                updates.append(f"{field} = ?")
                values.append(data[field])
        
        if not updates:
            return jsonify({"success": False, "message": "No fields to update"})
        
        values.append(candidate_id)
        query = f"UPDATE candidates SET {', '.join(updates)} WHERE id = ?"
        cur.execute(query, values)
        db.commit()
        
        return jsonify({"success": True, "message": "Candidate updated successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": f"Error: {str(e)}"})

@app.route("/api/admin/candidates/<int:candidate_id>", methods=["DELETE"])
@require_admin
def delete_candidate(candidate_id):
    """Delete a candidate (soft delete)"""
    try:
        db = get_db()
        cur = db.cursor()
        cur.execute("UPDATE candidates SET is_active = 0 WHERE id = ?", (candidate_id,))
        db.commit()
        return jsonify({"success": True, "message": "Candidate deleted successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": f"Error: {str(e)}"})

@app.route("/api/admin/users")
@require_admin
def get_users():
    """Get all users"""
    db = get_db()
    cur = db.cursor()
    
    # Check if student_id_number column exists
    cur.execute("PRAGMA table_info(users)")
    columns = [row[1] for row in cur.fetchall()]
    
    select_fields = ["id", "student_id", "email", "is_admin"]
    if "student_id_number" in columns:
        select_fields.insert(2, "student_id_number")
    
    select_fields.append("(SELECT COUNT(*) FROM votes WHERE votes.user_id = users.id) as vote_count")
    
    query = f"""
        SELECT {', '.join(select_fields)}
        FROM users 
        ORDER BY student_id
    """
    
    users = cur.execute(query).fetchall()
    users_list = [dict(row) for row in users]
    return jsonify({"success": True, "users": users_list})

@app.route("/api/admin/users/<int:user_id>/toggle_admin", methods=["POST"])
@require_admin
def toggle_user_admin(user_id):
    """Toggle admin status for a user"""
    try:
        db = get_db()
        cur = db.cursor()
        
        # Don't allow removing admin status from yourself
        if user_id == session.get("user_id"):
            return jsonify({"success": False, "message": "Cannot change your own admin status"})
        
        cur.execute("UPDATE users SET is_admin = NOT is_admin WHERE id = ?", (user_id,))
        db.commit()
        return jsonify({"success": True, "message": "User admin status updated"})
    except Exception as e:
        return jsonify({"success": False, "message": f"Error: {str(e)}"})

@app.route("/api/admin/users/<int:user_id>", methods=["DELETE"])
@require_admin
def delete_user(user_id):
    """Delete a user"""
    try:
        db = get_db()
        cur = db.cursor()
        
        # Don't allow deleting yourself
        if user_id == session.get("user_id"):
            return jsonify({"success": False, "message": "Cannot delete your own account"})
        
        # Check if user exists
        user = cur.execute("SELECT id, is_admin FROM users WHERE id = ?", (user_id,)).fetchone()
        if not user:
            return jsonify({"success": False, "message": "User not found"})
        
        # Delete user's votes first (cascade delete)
        cur.execute("DELETE FROM votes WHERE user_id = ?", (user_id,))
        
        # Delete the user
        cur.execute("DELETE FROM users WHERE id = ?", (user_id,))
        db.commit()
        
        return jsonify({"success": True, "message": "User deleted successfully"})
    except Exception as e:
        db.rollback()
        return jsonify({"success": False, "message": f"Error: {str(e)}"})

@app.route("/api/admin/reset-votes", methods=["POST"])
@require_admin
def reset_all_votes():
    """Reset all votes - delete all voting records"""
    try:
        db = get_db()
        cur = db.cursor()
        
        # Delete all votes
        cur.execute("DELETE FROM votes")
        db.commit()
        
        vote_count = cur.execute("SELECT COUNT(*) FROM votes").fetchone()[0]
        
        return jsonify({
            "success": True, 
            "message": "All votes have been reset successfully",
            "remaining_votes": vote_count
        })
    except Exception as e:
        db.rollback()
        return jsonify({"success": False, "message": f"Error: {str(e)}"})

@app.route("/api/admin/elections")
@require_admin
def get_elections():
    """Get all elections"""
    db = get_db()
    cur = db.cursor()
    elections = cur.execute("""
        SELECT id, election_type, start_date, end_date, start_datetime, end_datetime, 
               announcement_date, is_active, created_at
        FROM elections 
        ORDER BY created_at DESC
    """).fetchall()
    
    elections_list = [dict(row) for row in elections]
    return jsonify({"success": True, "elections": elections_list})

@app.route("/api/admin/elections", methods=["POST"])
@require_admin
def save_election():
    """Save election schedule"""
    try:
        election_type = request.form.get("election_type", "").strip()
        start_date = request.form.get("start_date", "").strip()
        end_date = request.form.get("end_date", "").strip()
        start_datetime = request.form.get("start_datetime", "").strip()
        end_datetime = request.form.get("end_datetime", "").strip()
        announcement_date = request.form.get("announcement_date", "").strip()
        
        if not election_type:
            return jsonify({"success": False, "message": "Election type is required"})
        
        # Use datetime if provided, otherwise fall back to date
        if not end_datetime and not end_date:
            return jsonify({"success": False, "message": "End date or end datetime is required"})
        
        db = get_db()
        cur = db.cursor()
        
        # Check if election type already exists
        existing = cur.execute("SELECT id FROM elections WHERE election_type = ? AND is_active = 1", 
                             (election_type,)).fetchone()
        
        if existing:
            # Update existing
            cur.execute("""
                UPDATE elections 
                SET start_date = ?, end_date = ?, start_datetime = ?, end_datetime = ?, announcement_date = ?
                WHERE id = ?
            """, (start_date or None, end_date or None, start_datetime or None, end_datetime or None, announcement_date or None, existing["id"]))
        else:
            # Insert new
            cur.execute("""
                INSERT INTO elections (election_type, start_date, end_date, start_datetime, end_datetime, announcement_date)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (election_type, start_date or None, end_date or None, start_datetime or None, end_datetime or None, announcement_date or None))
        
        db.commit()
        return jsonify({"success": True, "message": "Election schedule saved successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": f"Error: {str(e)}"})

@app.route("/api/admin/results")
@require_admin
def get_results():
    """Get election results"""
    try:
        election_type = request.args.get("election_type", "")
        
        db = get_db()
        cur = db.cursor()
        
        # Check which columns exist
        cur.execute("PRAGMA table_info(candidates)")
        columns = [row[1] for row in cur.fetchall()]
        
        # Build SELECT clause
        select_fields = ["c.id", "c.name", "COUNT(v.id) as vote_count"]
        group_fields = ["c.id", "c.name"]
        
        if "position" in columns:
            select_fields.insert(2, "c.position")
            group_fields.append("c.position")
        if "party" in columns:
            select_fields.insert(-1, "c.party")
            group_fields.append("c.party")
        if "election_type" in columns:
            select_fields.insert(-1, "c.election_type")
            group_fields.append("c.election_type")
        
        query = f"""
            SELECT {', '.join(select_fields)}
            FROM candidates c
            LEFT JOIN votes v ON c.id = v.candidate_id
        """
        params = []
        
        # Add WHERE clause
        where_clauses = []
        if "is_active" in columns:
            where_clauses.append("c.is_active = 1")
        if election_type and "election_type" in columns:
            where_clauses.append("c.election_type = ?")
            params.append(election_type)
        
        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)
        
        query += f" GROUP BY {', '.join(group_fields)} ORDER BY vote_count DESC, c.name"
        
        results = cur.execute(query, params).fetchall()
        results_list = [dict(row) for row in results]
        
        return jsonify({"success": True, "results": results_list})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# ------------------ LOGOUT ------------------
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

# ------------------ RUN ------------------
if __name__ == "__main__":
    init_db()
    app.run(debug=True)
