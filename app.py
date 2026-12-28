from flask import Flask, render_template, request, redirect, url_for, session, jsonify
import sqlite3
import os
import json
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
import subprocess
from pathlib import Path
from dotenv import load_dotenv
from flask_mail import Mail, Message

from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename


# FrameUp Reel views table
def ensure_reel_views_table():
    print("========== UNREAD DEBUG ==========")
    print("SESSION USER ID:", session.get("user_id"))

    if "user_id" not in session:
        print("NO USER ID IN SESSION")
        return {"unread_notifications": 0}

    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS reel_views (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            reel_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_read INTEGER NOT NULL DEFAULT 0,
            UNIQUE(user_id, reel_id)
        )
    """)
    # FRAMEUP — REEL DRAFTS TABLE
    
    conn.commit()

    conn.close()

app = Flask(__name__)

# FrameUp Story Music Library
def get_frameup_music_library():
    music_folder = Path("static/uploads/story_music")
    music_folder.mkdir(parents=True, exist_ok=True)

    allowed_extensions = {
        ".mp3",
        ".wav",
        ".ogg",
        ".m4a",
        ".aac",
        ".webm"
    }

    library = {}

    for file in sorted(music_folder.iterdir()):
        if not file.is_file():
            continue

        if file.suffix.lower() not in allowed_extensions:
            continue

        song_name = file.stem.replace("_", " ").replace("-", " ")
        artist = "FrameUp Music"

        metadata_file = file.with_suffix(".json")

        if metadata_file.exists():
            try:
                metadata = json.loads(
                    metadata_file.read_text()
                )

                song_name = metadata.get(
                    "name",
                    song_name
                ).strip()

                artist = metadata.get(
                    "artist",
                    "FrameUp Music"
                ).strip()

            except (json.JSONDecodeError, OSError):
                pass

        library[song_name] = {
            "filename": file.name,
            "artist": artist
        }

    return library


load_dotenv()
app.secret_key = os.getenv("SECRET_KEY")

load_dotenv()

app.config["MAIL_SERVER"] = "smtp.gmail.com"
app.config["MAIL_PORT"] = 465
app.config["MAIL_USE_SSL"] = True
app.config["MAIL_USERNAME"] = os.getenv("MAIL_USERNAME")
app.config["MAIL_PASSWORD"] = os.getenv("MAIL_PASSWORD")
app.config["MAIL_DEFAULT_SENDER"] = os.getenv("MAIL_USERNAME")

mail = Mail(app)

DATABASE = "social.db"

UPLOAD_FOLDER = "static/uploads"

ALLOWED_EXTENSIONS = {
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "mp4",
    "webm",
    "mov"
}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename):

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_EXTENSIONS
    )


def get_login_location(ip_address):
    if not ip_address:
        return "Unknown location"

    import ipaddress

    try:
        ip = ipaddress.ip_address(ip_address)

        if ip.is_loopback:
            return "Local"

        if ip.is_private or ip.is_link_local:
            return "Local network"

        # ChromeOS/Crostini and carrier-grade NAT can use
        # the shared 100.64.0.0/10 address range.
        if ip.version == 4:
            value = int(ip)
            shared_start = int(ipaddress.ip_address("100.64.0.0"))
            shared_end = int(ipaddress.ip_address("100.127.255.255"))

            if shared_start <= value <= shared_end:
                return "Local network"

    except ValueError:
        return "Unknown location"

    try:
        from urllib.request import urlopen
        import json

        url = (
            "http://ip-api.com/json/"
            + ip_address
            + "?fields=status,city,regionName,country"
        )

        with urlopen(url, timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))

        if data.get("status") != "success":
            return "Unknown location"

        parts = [
            data.get("city"),
            data.get("regionName"),
            data.get("country")
        ]

        return ", ".join(part for part in parts if part) or "Unknown location"

    except Exception:
        return "Unknown location"



def get_browser_login_location(latitude, longitude):
    if not latitude or not longitude:
        return None

    try:
        from urllib.request import Request, urlopen
        import json

        url = (
            "https://nominatim.openstreetmap.org/reverse"
            f"?lat={latitude}&lon={longitude}"
            "&format=json&zoom=10&addressdetails=1"
        )

        request = Request(
            url,
            headers={"User-Agent": "FrameUp/1.0"}
        )

        with urlopen(request, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))

        address = data.get("address", {})

        city = (
            address.get("city")
            or address.get("town")
            or address.get("municipality")
            or address.get("village")
            or address.get("county")
        )

        country = address.get("country")

        if city and country:
            return f"{city}, {country}"

        if country:
            return country

    except Exception as e:
        print("BROWSER LOCATION ERROR:", e)

    return None


def get_login_device(user_agent):
    user_agent = (user_agent or "").lower()

    if "android" in user_agent:
        device = "Android"
    elif "iphone" in user_agent:
        device = "iPhone"
    elif "ipad" in user_agent:
        device = "iPad"
    elif "windows" in user_agent:
        device = "Windows"
    elif "macintosh" in user_agent or "mac os" in user_agent:
        device = "Mac"
    elif "cros" in user_agent:
        device = "Chromebook"
    elif "linux" in user_agent:
        device = "Linux"
    else:
        device = "Unknown device"

    if "edg/" in user_agent:
        browser = "Edge"
    elif "chrome/" in user_agent and "edg/" not in user_agent:
        browser = "Chrome"
    elif "firefox/" in user_agent:
        browser = "Firefox"
    elif "safari/" in user_agent and "chrome/" not in user_agent:
        browser = "Safari"
    else:
        browser = "Browser"

    return f"{browser} • {device}"


def get_db():

    conn = sqlite3.connect(
        DATABASE,
        timeout=10
    )

    conn.row_factory = sqlite3.Row

    return conn


def notification_time_ago(timestamp):
    from datetime import datetime

    if not timestamp:
        return ""

    try:
        created = datetime.fromisoformat(str(timestamp))
    except (ValueError, TypeError):
        return str(timestamp)

    now = datetime.now()
    seconds = max(0, int((now - created).total_seconds()))

    if seconds < 60:
        return "just now"

    minutes = seconds // 60

    if minutes < 60:
        return f"{minutes}m"

    hours = minutes // 60

    if hours < 24:
        return f"{hours}h"

    days = hours // 24

    if days == 1:
        return "Yesterday"

    if days < 7:
        return f"{days}d"

    weeks = days // 7

    if weeks < 5:
        return f"{weeks}w"

    months = days // 30

    if months < 12:
        return f"{months}mo"

    years = days // 365

    return f"{years}y"


def message_local_time(timestamp):
    if not timestamp:
        return ""

    try:
        utc_time = datetime.fromisoformat(
            str(timestamp)
        ).replace(
            tzinfo=ZoneInfo("UTC")
        )

        rwanda_time = utc_time.astimezone(
            ZoneInfo("Africa/Kigali")
        )

        return rwanda_time.strftime("%H:%M")

    except (ValueError, TypeError):
        return str(timestamp)
    if not timestamp:
        return ""

    try:
        utc_time = datetime.fromisoformat(
            str(timestamp)
        ).replace(
            tzinfo=ZoneInfo("UTC")
        )

        rwanda_time = utc_time.astimezone(
            ZoneInfo("Africa/Kigali")
        )

        return rwanda_time.strftime("%H:%M")

    except (ValueError, TypeError):
        return str(timestamp)


@app.context_processor
def inject_theme():
    theme = "light"

    if "user_id" in session:
        conn = get_db()

        try:
            user = conn.execute(
                "SELECT theme FROM users WHERE id = ?",
                (session["user_id"],)
            ).fetchone()

            if user and user["theme"] in ("light", "dark"):
                theme = user["theme"]

        finally:
            conn.close()

    return {
        "theme": theme,
        "notification_time_ago": notification_time_ago,
        "message_local_time": message_local_time
    }

@app.context_processor
def inject_unread_notifications():

    print("========== FRAMEUP MESSAGE DEBUG ==========")
    print("SESSION USER ID =", session.get("user_id"))

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    try:
        row = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM notifications
            WHERE user_id = ?
            AND is_read = 0
            """,
            (session["user_id"],)
        ).fetchone()

        unread_notifications = row["count"] if row else 0

        message_row = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM messages
            WHERE receiver_id = ?
            AND is_read = 0
            """,
            (session["user_id"],)
        ).fetchone()

        unread_messages = message_row["count"] if message_row else 0

    finally:
        conn.close()

    return {
        "unread_notifications": unread_notifications,
        "unread_messages": unread_messages
    }


@app.context_processor
def inject_story_status():
    if "user_id" not in session:
        return {"active_story_users": set()}

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    try:
        rows = conn.execute(
            """
            SELECT DISTINCT user_id
            FROM stories
            WHERE expires_at > datetime('now', 'localtime')
            """
        ).fetchall()

        active_story_users = {row["user_id"] for row in rows}

    finally:
        conn.close()

    return {
        "active_story_users": active_story_users
    }


@app.context_processor
def inject_admin_status():
    is_admin = 0

    if "user_id" in session:
        conn = get_db()

        try:
            user = conn.execute(
                "SELECT is_admin FROM users WHERE id = ?",
                (session["user_id"],)
            ).fetchone()

            if user:
                is_admin = user["is_admin"] or 0

        finally:
            conn.close()

    return {
        "is_admin": is_admin
    }



def save_music_file(music):
    if not music or not music.filename:
        return None

    music_allowed = {"mp3", "wav", "ogg", "m4a"}

    original_music = secure_filename(music.filename)

    if "." not in original_music:
        return None

    extension = original_music.rsplit(".", 1)[1].lower()

    if extension not in music_allowed:
        return None

    filename = f"{uuid.uuid4().hex}.{extension}"

    os.makedirs(
        "static/uploads/music",
        exist_ok=True
    )

    music.save(
        os.path.join(
            "static/uploads/music",
            filename
        )
    )

    return filename

def init_db():

    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )

    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            content TEXT,
            image_filename TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )

    """)

    # Archive support for posts
    try:
        conn.execute(
            "ALTER TABLE posts ADD COLUMN is_archived INTEGER DEFAULT 0"
        )
    except Exception:
        pass

    # Hide like count support for posts
    try:
        conn.execute(
            "ALTER TABLE posts ADD COLUMN hide_like_count INTEGER DEFAULT 0"
        )
    except Exception:
        pass

    # Per-post commenting control
    try:
        conn.execute(
            "ALTER TABLE posts ADD COLUMN comments_disabled INTEGER DEFAULT 0"
        )
    except Exception:
        pass

    # Aspect ratio support for posts
    try:
        conn.execute(
            "ALTER TABLE posts ADD COLUMN aspect_ratio TEXT DEFAULT '4:5'"
        )
    except Exception:
        pass

    # Music support for posts
    try:
        conn.execute(
            "ALTER TABLE posts ADD COLUMN music_name TEXT DEFAULT NULL"
        )
    except Exception:
        pass

    try:
        conn.execute(
            "ALTER TABLE posts ADD COLUMN music_filename TEXT DEFAULT NULL"
        )
    except Exception:
        pass

    conn.execute("""
        CREATE TABLE IF NOT EXISTS likes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            post_id INTEGER NOT NULL,
            UNIQUE(user_id, post_id)
        )

    """)
    conn.execute("""
    CREATE TABLE IF NOT EXISTS comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        post_id INTEGER NOT NULL,
        content TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(post_id) REFERENCES posts(id)
    )

""")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS comment_likes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            comment_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, comment_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(comment_id) REFERENCES comments(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS follows (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            follower_id INTEGER NOT NULL,
            following_id INTEGER NOT NULL,
            UNIQUE(follower_id, following_id)
        )

    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS reel_reposts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            reel_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, reel_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(reel_id) REFERENCES reels(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(sender_id) REFERENCES users(id),
            FOREIGN KEY(receiver_id) REFERENCES users(id)
        )

    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            caller_id INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            call_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ringing',
            offer TEXT,
            answer TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(caller_id) REFERENCES users(id),
            FOREIGN KEY(receiver_id) REFERENCES users(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS call_candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            call_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            candidate TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(call_id) REFERENCES calls(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS story_views (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            story_id INTEGER NOT NULL,
            viewer_id INTEGER NOT NULL,
            viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(story_id, viewer_id),
            FOREIGN KEY(story_id) REFERENCES stories(id),
            FOREIGN KEY(viewer_id) REFERENCES users(id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS story_reactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            story_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            reaction TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(story_id, user_id),
            FOREIGN KEY(story_id) REFERENCES stories(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS story_replies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            story_id INTEGER NOT NULL,
            sender_id INTEGER NOT NULL,
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(story_id) REFERENCES stories(id),
            FOREIGN KEY(sender_id) REFERENCES users(id)
        )
    """)

    columns = conn.execute(
        "PRAGMA table_info(posts)"
    ).fetchall()

    column_names = [
        column["name"]
        for column in columns
    ]

    if "image_filename" not in column_names:

        conn.execute(
            "ALTER TABLE posts ADD COLUMN image_filename TEXT"
        )

    
    # FRAMEUP — REEL DRAFTS TABLE
    conn.execute("""
        CREATE TABLE IF NOT EXISTS reel_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            video_filename TEXT NOT NULL,
            caption TEXT DEFAULT '',
            cover_filename TEXT DEFAULT NULL,
            music_filename TEXT DEFAULT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)
    # FRAMEUP — REEL MUSIC TRIM COLUMNS
    reel_draft_columns = {
        row[1]
        for row in conn.execute(
            "PRAGMA table_info(reel_drafts)"
        ).fetchall()
    }

    if "music_start" not in reel_draft_columns:
        conn.execute(
            "ALTER TABLE reel_drafts ADD COLUMN music_start REAL"
        )

    if "music_end" not in reel_draft_columns:
        conn.execute(
            "ALTER TABLE reel_drafts ADD COLUMN music_end REAL"
        )
    if "original_volume" not in reel_draft_columns:
        conn.execute(
            "ALTER TABLE reel_drafts ADD COLUMN original_volume REAL DEFAULT 1.0"
        )

    if "music_volume" not in reel_draft_columns:
        conn.execute(
            "ALTER TABLE reel_drafts ADD COLUMN music_volume REAL DEFAULT 1.0"
        )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS post_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            post_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, post_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(post_id) REFERENCES posts(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS post_favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            post_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, post_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(post_id) REFERENCES posts(id)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS admin_activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            action TEXT NOT NULL,
            target_user_id INTEGER,
            target_id INTEGER,
            details TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(target_user_id) REFERENCES users(id)
        )
    """)

    conn.commit()

    conn.close()



def deliver_promotion(conn, viewer_id):
    """
    Deliver one eligible active promotion to a viewer.

    Returns the promotion row if one was delivered,
    otherwise returns None.
    """

    from datetime import datetime

    now = datetime.utcnow()

    promotion = conn.execute(
        """
        SELECT
            pr.id,
            pr.post_id,
            pr.user_id,
            pr.total_budget,
            pr.spent_amount,
            pr.ended_at
        FROM promotions pr
        WHERE pr.status = 'active'
          AND pr.user_id != ?
          AND pr.spent_amount < pr.total_budget
          AND EXISTS (
              SELECT 1
              FROM promotion_payments pp
              WHERE pp.promotion_id = pr.id
                AND pp.user_id = pr.user_id
                AND pp.status = 'paid'
          )
          AND (
              pr.ended_at IS NULL
              OR datetime(pr.ended_at) > datetime('now')
          )
        ORDER BY pr.id DESC
        LIMIT 1
        """,
        (viewer_id,)
    ).fetchone()

    if not promotion:
        return None

    # Prevent the same viewer from being charged repeatedly
    # for the same promotion.
    already_delivered = conn.execute(
        """
        SELECT id
        FROM promotion_deliveries
        WHERE promotion_id = ?
          AND viewer_id = ?
        LIMIT 1
        """,
        (promotion["id"], viewer_id)
    ).fetchone()

    if already_delivered:
        return promotion

    remaining = round(
        promotion["total_budget"] - promotion["spent_amount"],
        2
    )

    if remaining <= 0:
        conn.execute(
            """
            UPDATE promotions
            SET status = 'paused'
            WHERE id = ?
            """,
            (promotion["id"],)
        )
        return None

    # Internal delivery cost.
    cost = min(0.01, remaining)

    conn.execute(
        """
        INSERT INTO promotion_deliveries
        (
            promotion_id,
            viewer_id,
            cost
        )
        VALUES (?, ?, ?)
        """,
        (
            promotion["id"],
            viewer_id,
            cost
        )
    )

    conn.execute(
        """
        UPDATE promotions
        SET impressions = impressions + 1,
            spent_amount = spent_amount + ?
        WHERE id = ?
        """,
        (
            cost,
            promotion["id"]
        )
    )

    new_spent = promotion["spent_amount"] + cost

    if new_spent >= promotion["total_budget"]:
        conn.execute(
            """
            UPDATE promotions
            SET status = 'paused'
            WHERE id = ?
            """,
            (promotion["id"],)
        )

    conn.commit()

    return promotion


@app.route("/")
def home():
    if "user_id" not in session:
        return render_template("index.html")


    conn = get_db()

    current_user = conn.execute(
        "SELECT profile_picture FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    profile_picture = current_user["profile_picture"] if current_user else ""

    posts = conn.execute("""
        SELECT
            posts.id,
            posts.content,
            posts.image_filename,
            posts.media_type,
            posts.aspect_ratio,
            posts.cover_filename,
            posts.music_name,
            posts.music_filename,
            posts.created_at,
            posts.hide_like_count,
            posts.comments_disabled,
            users.id AS user_id,
            users.name,
            users.username,
            users.profile_picture,
            users.is_blue_verified,
            users.is_verified,
            (
                SELECT COUNT(*)
                FROM reposts
                WHERE reposts.post_id = posts.id
            ) AS repost_count,

            EXISTS(
                SELECT 1
                FROM likes
                WHERE likes.post_id = posts.id
                AND likes.user_id = ?
            ) AS user_liked,

            EXISTS(
                SELECT 1
                FROM reposts
                WHERE reposts.post_id = posts.id
                AND reposts.user_id = ?
            ) AS user_reposted,

            EXISTS(
                SELECT 1
                FROM follows
                WHERE follows.follower_id = ?
                AND follows.following_id = posts.user_id
            ) AS is_following,

            EXISTS(
                SELECT 1
                FROM post_favorites
                WHERE post_favorites.user_id = ?
                AND post_favorites.post_id = posts.id
            ) AS is_favorited

        FROM posts

        JOIN users
        ON posts.user_id = users.id

        LEFT JOIN likes
        ON posts.id = likes.post_id

        GROUP BY posts.id

        ORDER BY posts.id DESC
    """, (
        session["user_id"],
        session["user_id"],
        session["user_id"],
        session["user_id"]
    )).fetchall()

    # Deliver one active promotion through the normal feed.
    promoted_post_id = None
    promoted_promotion_id = None

    promotion = deliver_promotion(
        conn,
        session["user_id"]
    )

    if promotion:
        promoted_post_id = promotion["post_id"]
        promoted_promotion_id = promotion["id"]

        # Move the promoted post to the top of the existing feed.
        promoted_post = None
        remaining_posts = []

        for post in posts:
            if post["id"] == promoted_post_id:
                promoted_post = dict(post)
                promoted_post["is_promoted"] = True
                promoted_post["promotion_id"] = promoted_promotion_id
            else:
                remaining_posts.append(post)

        if promoted_post:
            posts = [promoted_post] + remaining_posts

    comments = {}

    for post in posts:
        comments[post["id"]] = conn.execute(
            """
            SELECT
                comments.id,
                comments.content,
                comments.created_at,
                users.username,

                COUNT(comment_likes.id) AS like_count,

                EXISTS(
                    SELECT 1
                    FROM comment_likes AS my_likes
                    WHERE my_likes.comment_id = comments.id
                    AND my_likes.user_id = ?
                ) AS user_liked

            FROM comments

            JOIN users
            ON comments.user_id = users.id

            LEFT JOIN comment_likes
            ON comments.id = comment_likes.comment_id

            WHERE comments.post_id = ?

            GROUP BY comments.id

            ORDER BY comments.id ASC
            """,
            (session["user_id"], post["id"])
        ).fetchall()

    # Load one story per user for the Home story bar.
    # The newest story represents that user's story group.
    stories = conn.execute(
        """
        SELECT
            stories.id,
            stories.user_id,
            stories.media_filename,
            stories.media_type,
            stories.caption,
            stories.created_at,
            users.name,
            users.username,
            users.profile_picture,
            EXISTS (
                SELECT 1
                FROM story_views
                WHERE story_views.story_id = stories.id
                AND story_views.viewer_id = ?
            ) AS viewed
        FROM stories
        JOIN users
        ON stories.user_id = users.id
        WHERE stories.expires_at > datetime('now', 'localtime')
        AND stories.id = (
            SELECT MAX(s2.id)
                FROM stories s2
            WHERE s2.user_id = stories.user_id
            AND s2.expires_at > datetime('now', 'localtime')
        )
        ORDER BY
            CASE WHEN stories.user_id = ? THEN 0 ELSE 1 END,
            stories.id DESC
        """, (session["user_id"], session["user_id"])).fetchall()
    current_user = conn.execute(
        "SELECT is_admin, name, profile_picture, theme FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    current_story = conn.execute(
        """
        SELECT id
        FROM stories
        WHERE user_id = ?
        AND expires_at > datetime('now', 'localtime')
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],)
    ).fetchone()

    current_story_id = current_story["id"] if current_story else None

    profile_picture = current_user["profile_picture"] if current_user else ""

    # Load real users for the "Suggested for you" section.
    # Exclude the current user and anyone they already follow.
    suggestions = conn.execute(
        """
        SELECT
            users.id,
            COALESCE(NULLIF(users.name, ''), users.username) AS display_name,
            users.name,
            users.username,
            users.profile_picture
        FROM users
        WHERE users.id != ?
        AND users.id NOT IN (
            SELECT following_id
            FROM follows
            WHERE follower_id = ?
        )
        ORDER BY users.id DESC
        LIMIT 5
        """,
        (session["user_id"], session["user_id"])
        ).fetchall()

    # Load users tagged in each post
    post_tags_by_post = {}
    for post in posts:

        post_tags = conn.execute(
            """
            SELECT
                users.id,
                users.username,
                users.name,
                users.profile_picture
            FROM post_tags
            JOIN users
            ON post_tags.user_id = users.id
            WHERE post_tags.post_id = ?
            ORDER BY post_tags.id ASC
            """,
            (post["id"],)
        ).fetchall()

        post_tags_by_post[post["id"]] = post_tags

    # =========================================================
    # FLOATING MESSAGES — HOME PAGE DATA
    # =========================================================
    message_users = conn.execute(
        """
        SELECT
            u.id,
            u.username,
            u.profile_picture,
            (
                SELECT m.content
                FROM messages m
                WHERE
                    (
                        m.sender_id = ?
                        AND m.receiver_id = u.id
                    )
                    OR
                    (
                        m.sender_id = u.id
                        AND m.receiver_id = ?
                    )
                ORDER BY m.id DESC
                LIMIT 1
            ) AS last_message_content,
            (
                SELECT COUNT(*)
                FROM messages m2
                WHERE
                    m2.sender_id = u.id
                    AND m2.receiver_id = ?
                    AND m2.is_read = 0
            ) AS unread_count
        FROM users u
        WHERE u.id != ?
        AND EXISTS (
            SELECT 1
            FROM messages m3
            WHERE
                (m3.sender_id = ? AND m3.receiver_id = u.id)
                OR
                (m3.sender_id = u.id AND m3.receiver_id = ?)
        )
        ORDER BY (
            SELECT MAX(m4.id)
            FROM messages m4
            WHERE
                (m4.sender_id = ? AND m4.receiver_id = u.id)
                OR
                (m4.sender_id = u.id AND m4.receiver_id = ?)
        ) DESC
        LIMIT 3
        """,
        (
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"]
        )
    ).fetchall()

    conn.close()

    return render_template(
        "home.html",
        posts=posts,
        post_tags_by_post=post_tags_by_post,
        comments=comments,
        stories=stories,
        suggestions=suggestions,
        message_users=message_users,
        promoted_post_id=promoted_post_id,
        profile_picture=profile_picture,
        username=session["username"],
        current_name=current_user["name"],
        is_admin=current_user["is_admin"],
        current_story_id=current_story_id,
        theme=current_user["theme"] or "light"
    )


@app.route("/signup", methods=["GET", "POST"])
def signup():

    if request.method == "POST":

        name = request.form["name"].strip()
        username = request.form["username"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        if not name or not username or not email or not password:
            return "Please fill in all fields."

        conn = get_db()

        existing_username = conn.execute(
            """
            SELECT id, is_verified
            FROM users
            WHERE username = ?
            """,
            (username,)
        ).fetchone()

        if existing_username and existing_username["is_verified"]:
            conn.close()
            return "That username is already taken."

        hashed_password = generate_password_hash(password)

        verification_code = str(uuid.uuid4().int)[-6:]

        from datetime import datetime, timedelta

        verification_expires = (
            datetime.now() + timedelta(minutes=10)
        ).isoformat()

        try:

            if existing_username:
                conn.execute(
                    """
                    UPDATE users
                    SET name = ?,
                        email = ?,
                        password = ?,
                        is_verified = 0,
                        email_verified = 0,
                        verification_code = ?,
                        verification_expires = ?
                    WHERE id = ?
                    """,
                    (
                        name,
                        email,
                        hashed_password,
                        verification_code,
                        verification_expires,
                        existing_username["id"]
                    )
                )

                new_user_id = existing_username["id"]

            else:
                cursor = conn.execute(
                    """
                    INSERT INTO users
                    (name, username, email, password, is_verified,
                     verification_code, verification_expires)
                    VALUES (?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        name,
                        username,
                        email,
                        hashed_password,
                        verification_code,
                        verification_expires
                    )
                )

                new_user_id = cursor.lastrowid

            conn.commit()

            message = Message(
                subject="Your FrameUp confirmation code",
                sender=app.config["MAIL_DEFAULT_SENDER"],
                recipients=[email]
            )

            message.body = f"""Welcome to FrameUp!

Your confirmation code is:

{verification_code}

This code expires in 10 minutes.

Enter this code on FrameUp to confirm your email address.

If you did not create this account, you can ignore this email.

— FrameUp Security
"""

            mail.send(message)

        except Exception as e:

            print("EMAIL ERROR:", e)

            conn.rollback()
            conn.close()

            return "We couldn't send the confirmation email. Please try again."

        conn.close()

        session["verification_user_id"] = new_user_id

        return redirect(url_for("verify_email"))

    return render_template("signup.html")


@app.route("/verify-email", methods=["GET", "POST"])
def verify_email():

    verification_user_id = session.get("verification_user_id")

    if not verification_user_id:
        return redirect(url_for("signup"))

    conn = get_db()

    user = conn.execute(
        """
        SELECT *
        FROM users
        WHERE id = ?
        AND is_verified = 0
        """,
        (verification_user_id,)
    ).fetchone()

    if not user:
        conn.close()
        session.pop("verification_user_id", None)
        return redirect(url_for("login"))

    if request.method == "POST":

        code = request.form.get("code", "").strip()

        from datetime import datetime

        verification_expires = user["verification_expires"]

        if not verification_expires:
            conn.close()
            return "Your confirmation code is missing or invalid. Please request a new code."

        try:
            expires = datetime.fromisoformat(verification_expires)
        except ValueError:
            conn.close()
            return "Your confirmation code is invalid. Please request a new code."

        if datetime.now() > expires:
            conn.close()
            return "Your confirmation code has expired. Please request a new code."

        if code != user["verification_code"]:
            conn.close()
            return "Incorrect confirmation code."

        conn.execute(
            """
            UPDATE users
            SET is_verified = 1,
                email_verified = 1,
                verification_code = '',
                verification_expires = ''
            WHERE id = ?
            """,
            (user["id"],)
        )

        conn.commit()
        conn.close()

        session.pop("verification_user_id", None)

        session["user_id"] = user["id"]
        session["username"] = user["username"]

        return redirect(url_for("home"))

    email = user["email"]

    conn.close()

    return render_template(
        "verify_email.html",
        email=email
    )


@app.route("/resend-verification", methods=["POST"])
def resend_verification():

    verification_user_id = session.get("verification_user_id")

    if not verification_user_id:
        return redirect(url_for("signup"))

    conn = get_db()

    user = conn.execute(
        """
        SELECT *
        FROM users
        WHERE id = ?
        AND is_verified = 0
        """,
        (verification_user_id,)
    ).fetchone()

    if not user:
        conn.close()
        session.pop("verification_user_id", None)
        return redirect(url_for("login"))

    from datetime import datetime, timedelta

    verification_code = str(uuid.uuid4().int)[-6:]

    verification_expires = (
        datetime.now() + timedelta(minutes=10)
    ).isoformat()

    conn.execute(
        """
        UPDATE users
        SET verification_code = ?,
            verification_expires = ?
        WHERE id = ?
        """,
        (
            verification_code,
            verification_expires,
            user["id"]
        )
    )

    conn.commit()

    try:

        message = Message(
            subject="Your new FrameUp confirmation code",
            sender=app.config["MAIL_DEFAULT_SENDER"],
            recipients=[user["email"]]
        )

        message.body = f"""Your new FrameUp confirmation code is:

{verification_code}

This code expires in 10 minutes.

If you did not request this code, you can ignore this email.

— FrameUp Security
"""

        mail.send(message)

        conn.close()

        return redirect(url_for("verify_email"))

    except Exception as e:

        print("RESEND EMAIL ERROR:", e)

        conn.close()

        return "We couldn't resend the confirmation email. Please try again."


@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        username = request.form["username"].strip()
        password = request.form["password"]

        conn = get_db()

        user = conn.execute(
            """
            SELECT *
            FROM users
            WHERE username = ?
            """,
            (username,)
        ).fetchone()

        print("LOGIN DEBUG - username:", repr(username))
        print("LOGIN DEBUG - user found:", bool(user))
        print(
            "LOGIN DEBUG - password matches:",
            bool(user) and check_password_hash(user["password"], password)
        )

        if user and check_password_hash(
            user["password"],
            password
        ):

            # Require email verification before allowing login.
            if not user["is_verified"]:
                conn.close()

                session["verification_user_id"] = user["id"]

                return redirect(url_for("verify_email"))

            from datetime import datetime

            if user["is_deactivated"]:
                conn.close()
                return render_template("account-deactivated.html"), 403

            if user["suspended_until"]:

                suspended_until = datetime.fromisoformat(
                    user["suspended_until"]
                )

                if datetime.now() < suspended_until:
                    conn.close()
                    return render_template("account-suspended.html"), 403

                else:
                    conn.execute(
                        "UPDATE users SET suspended_until = NULL WHERE id = ?",
                        (user["id"],)
                    )
                    conn.commit()

            session["user_id"] = user["id"]
            session["username"] = user["username"]

            # Get browser-provided location when available.
            browser_location = get_browser_login_location(
                request.form.get("location_latitude", "").strip(),
                request.form.get("location_longitude", "").strip()
            )

            login_location = (
                browser_location
                or get_login_location(request.remote_addr or "")
            )

            # Record successful login
            conn.execute(
                """
                INSERT INTO login_activity
                (user_id, username, login_time, device, ip_address, location)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user["id"],
                    user["username"],
                    datetime.now().isoformat(),
                    get_login_device(request.headers.get("User-Agent", "")),
                    request.remote_addr or "Unknown",
                    login_location
                )
            )

            story_id = conn.execute(
                "SELECT last_insert_rowid()"
            ).fetchone()[0]

            mentioned_users = request.form.get(
                "mentioned_users",
                ""
            ).strip()

            print("STORY MENTION DEBUG:", mentioned_users)

            actor = conn.execute(
                "SELECT username FROM users WHERE id = ?",
                (session["user_id"],)
            ).fetchone()

            username = actor["username"] if actor else "User"

            if mentioned_users:

                for user_id in mentioned_users.split(","):

                    user_id = user_id.strip()

                    if not user_id.isdigit():
                        continue

                    user_id = int(user_id)

                    if user_id == session["user_id"]:
                        continue

                    target = conn.execute(
                        """
                        SELECT id, allow_mentions, notify_mentions
                        FROM users
                        WHERE id = ?
                        """,
                        (user_id,)
                    ).fetchone()

                    if not target:
                        continue

                    if not target["allow_mentions"]:
                        continue

                    conn.execute(
                        """
                        INSERT OR IGNORE INTO story_mentions
                        (story_id, user_id)
                        VALUES (?, ?)
                        """,
                        (story_id, user_id)
                    )

                    if target["notify_mentions"]:

                        conn.execute(
                            """
                            INSERT INTO notifications
                            (user_id, sender_id, type, message)
                            VALUES (?, ?, ?, ?)
                            """,
                            (
                                user_id,
                                session["user_id"],
                                "mention",
                                f"{username} mentioned you in a story."
                            )
                        )

            conn.commit()
            conn.close()

            return redirect(url_for("home"))

        conn.close()

        return "Incorrect username or password."

    return render_template("login.html")


@app.route("/frameup-music-library")
def frameup_music_library():
    if "user_id" not in session:
        return jsonify([])

    library = get_frameup_music_library()

    return jsonify([
        {
            "name": name,
            "artist": data["artist"],
            "filename": data["filename"]
        }
        for name, data in library.items()
    ])


@app.route("/create")
def create():
    if "user_id" not in session:
        return redirect(url_for("login"))

    return render_template("post_editor.html")

@app.route("/create_post", methods=["POST"])
def create_post():

    if "user_id" not in session:
        return redirect(url_for("login"))

    content = request.form.get("content", "").strip()

    # Optional music for normal posts
    music_name = request.form.get("music_name", "").strip()
    music_filename = ""

    # Music selected from the post editor
    music_file = request.files.get("music")

    if music_file and music_file.filename:
        try:
            music_filename = save_music_file(music_file)
            music_name = Path(music_file.filename).stem.replace("_", " ").replace("-", " ")
        except Exception as e:
            print("DEBUG post music upload failed:", e)
            return "The music file could not be uploaded.", 400

    # Music selected from the FrameUp music library
    elif music_name:
        music_library = get_frameup_music_library()

        if music_name not in music_library:
            return "Invalid music selection.", 400

        music_filename = music_library[music_name]["filename"]

        # FrameUp library files live in story_music, while normal
        # post playback reads from uploads/music. Copy the selected
        # library track into the post-music folder.
        library_file = Path("static/uploads/story_music") / music_filename
        post_music_folder = Path("static/uploads/music")
        post_music_folder.mkdir(parents=True, exist_ok=True)

        if not library_file.is_file():
            return "Selected FrameUp music file was not found.", 400

        post_music_file = post_music_folder / music_filename
        if not post_music_file.exists():
            post_music_file.write_bytes(library_file.read_bytes())

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    actor = conn.execute(
        "SELECT username FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    username = actor["username"] if actor else "User"

    media = request.files.get("image")

    if not media or not media.filename:
        return "Please choose a photo or video."

    filename = secure_filename(media.filename)

    if "." not in filename:
        return "Invalid file."

    extension = filename.rsplit(".", 1)[1].lower()

    image_extensions = {
        "png", "jpg", "jpeg", "gif", "webp"
    }

    video_extensions = {
        "mp4", "webm", "mov"
    }

    if extension in image_extensions:
        media_type = "image"

    elif extension in video_extensions:
        media_type = "video"

    else:
        return "That photo or video type is not allowed."

    filename = f"{uuid.uuid4().hex}.{extension}"

    media.save(
        os.path.join(
            app.config["UPLOAD_FOLDER"],
            filename
        )
    )

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    # Automatically detect the uploaded media aspect ratio.
    aspect_ratio = "1:1"

    file_path = os.path.join(
        app.config["UPLOAD_FOLDER"],
        filename
    )

    try:
        if media_type == "image":
            from PIL import Image

            with Image.open(file_path) as img:
                width, height = img.size

        else:
            width = 1
            height = 1

        if width > 0 and height > 0:
            aspect_ratio = f"{width / height:.6f}"

    except Exception as e:
        print("DEBUG aspect ratio detection failed:", e)

    conn.execute(
        """
        INSERT INTO posts
        (
            user_id,
            content,
            image_filename,
            media_type,
            aspect_ratio,
            music_name,
            music_filename
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session["user_id"],
            content,
            filename,
            media_type,
            aspect_ratio,
            music_name or None,
            music_filename or None
        )
    )
    tagged_users = request.form.get("tagged_users", "").strip()

    print("DEBUG tagged_users:", repr(tagged_users))

    if tagged_users:
        post_id = conn.execute(
            "SELECT last_insert_rowid()"
        ).fetchone()[0]

        for user_id in tagged_users.split(","):

            user_id = user_id.strip()

            if not user_id.isdigit():
                continue

            target = conn.execute(
                """
                SELECT id, allow_tags
                FROM users
                WHERE id = ?
                """,
                (int(user_id),)
            ).fetchone()

            if not target:
                continue

            if not target["allow_tags"]:
                continue

            if int(user_id) == session["user_id"]:
                continue

            conn.execute(
                """
                INSERT OR IGNORE INTO post_tags
                (post_id, user_id)
                VALUES (?, ?)
                """,
                (post_id, int(user_id))
            )

            if target["allow_tags"]:
                notify_tags = conn.execute(
                    """
                    SELECT notify_tags
                    FROM users
                    WHERE id = ?
                    """,
                    (int(user_id),)
                ).fetchone()

                print("DEBUG notify_tags:", dict(notify_tags) if notify_tags else None)

                if notify_tags and notify_tags["notify_tags"]:
                    conn.execute(
                        """
                        INSERT INTO notifications
                        (user_id, sender_id, type, message, post_id)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            int(user_id),
                            session["user_id"],
                            "tag",
                            f'{username} tagged you in a post.',
                            post_id
                        )
                    )
    conn.commit()
    conn.close()

    return redirect(url_for("home"))


@app.route("/post/<int:post_id>")
def view_post(post_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    post = conn.execute(
        """
        SELECT
            posts.id,
            posts.content,
            posts.image_filename,
            posts.media_type,
            posts.created_at,
            users.id AS user_id,
            users.name,
            users.username,
            users.profile_picture,
            users.is_verified,
            users.is_blue_verified,

            (
                SELECT COUNT(*)
                FROM likes
                WHERE likes.post_id = posts.id
            ) AS like_count,

            (
                SELECT COUNT(*)
                FROM reposts
                WHERE reposts.post_id = posts.id
            ) AS repost_count,

            EXISTS(
                SELECT 1
                FROM likes
                WHERE likes.post_id = posts.id
                AND likes.user_id = ?
            ) AS user_liked,

            EXISTS(
                SELECT 1
                FROM reposts
                WHERE reposts.post_id = posts.id
                AND reposts.user_id = ?
            ) AS user_reposted

        FROM posts
        JOIN users
        ON posts.user_id = users.id
        WHERE posts.id = ?
        """,
        (session["user_id"], session["user_id"], post_id)
    ).fetchone()

    if post is None:
        conn.close()
        return "Post not found.", 404

    comments = conn.execute(
        """
        SELECT
            comments.id,
            comments.content,
            comments.created_at,
            users.username
        FROM comments
        JOIN users
        ON comments.user_id = users.id
        WHERE comments.post_id = ?
        ORDER BY comments.id ASC
        """,
        (post_id,)
    ).fetchall()

    conn.close()

    return render_template(
        "post.html",
        post=post,
        comments=comments
    )


@app.route("/comment/<int:post_id>", methods=["POST"])
def add_comment(post_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    content = request.form.get("content", "").strip()

    if not content:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"success": False, "error": "Comment cannot be empty."}), 400
        return redirect(url_for("home"))

    if len(content) > 500:
        content = content[:500]

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    post = conn.execute(
        """
        SELECT id, user_id
        FROM posts
        WHERE id = ?
        """,
        (post_id,)
    ).fetchone()

    if post is None:
        conn.close()

        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"success": False, "error": "Post not found."}), 404

        return redirect(url_for("home"))

    comment_settings = conn.execute(
        """
        SELECT allow_comments
        FROM users
        WHERE id = ?
        """,
        (post["user_id"],)
    ).fetchone()

    if comment_settings and not comment_settings["allow_comments"]:
        conn.close()

        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({
                "success": False,
                "error": "This user doesn't allow comments."
            }), 403

        return redirect(url_for("home"))

    cursor = conn.execute(
        """
        INSERT INTO comments
        (user_id, post_id, content)
        VALUES (?, ?, ?)
        """,
        (
            session["user_id"],
            post_id,
            content
        )
    )

    comment_id = cursor.lastrowid

    actor = conn.execute(
        """
        SELECT username
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    username = actor["username"] if actor else "User"

    # Notify the post owner, but never notify yourself.
    if post["user_id"] != session["user_id"]:
        conn.execute(
            """
            INSERT INTO notifications
            (user_id, sender_id, type, message, post_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                post["user_id"],
                session["user_id"],
                "comment",
                f'{username} commented on your post.',
                post_id
            )
        )

    conn.commit()
    conn.close()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({
            "success": True,
            "comment": {
                "id": comment_id,
                "username": username,
                "content": content
            }
        })

    return redirect(url_for("home"))


@app.route("/comment/<int:comment_id>/like", methods=["POST"])
def like_comment(comment_id):

    if "user_id" not in session:
        return jsonify({"success": False, "error": "Login required."}), 401

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    comment = conn.execute(
        """
        SELECT id
        FROM comments
        WHERE id = ?
        """,
        (comment_id,)
    ).fetchone()

    if comment is None:
        conn.close()
        return jsonify({"success": False, "error": "Comment not found."}), 404

    existing = conn.execute(
        """
        SELECT id
        FROM comment_likes
        WHERE user_id = ?
        AND comment_id = ?
        """,
        (session["user_id"], comment_id)
    ).fetchone()

    if existing:
        conn.execute(
            """
            DELETE FROM comment_likes
            WHERE user_id = ?
            AND comment_id = ?
            """,
            (session["user_id"], comment_id)
        )
        liked = False
    else:
        conn.execute(
            """
            INSERT INTO comment_likes
            (user_id, comment_id)
            VALUES (?, ?)
            """,
            (session["user_id"], comment_id)
        )
        liked = True

    count = conn.execute(
        """
        SELECT COUNT(*)
        FROM comment_likes
        WHERE comment_id = ?
        """,
        (comment_id,)
    ).fetchone()[0]

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "liked": liked,
        "count": count
    })


@app.route("/repost/<int:post_id>", methods=["POST"])
def repost_post(post_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    # Make sure the post exists.
    post = conn.execute(
        """
        SELECT user_id
        FROM posts
        WHERE id = ?
        """,
        (post_id,)
    ).fetchone()

    if not post:
        return redirect(url_for("home"))

    existing_repost = conn.execute(
        """
        SELECT id
        FROM reposts
        WHERE user_id = ?
        AND post_id = ?
        """,
        (
            session["user_id"],
            post_id
        )
    ).fetchone()

    if existing_repost:

        # Clicking again removes the repost.
        conn.execute(
            "DELETE FROM reposts WHERE id = ?",
            (existing_repost["id"],)
        )

    else:

        # Create the repost.
        conn.execute(
            """
            INSERT INTO reposts
            (user_id, post_id)
            VALUES (?, ?)
            """,
            (
                session["user_id"],
                post_id
            )
        )

    conn.commit()

    return redirect(url_for("home"))


@app.route("/like/<int:post_id>", methods=["POST"])
def like_post(post_id):

    print("DEBUG LIKE:", {
        "session_user_id": session.get("user_id"),
        "post_id": post_id
    }, flush=True)

    if "user_id" not in session:

        return redirect(url_for("login"))

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    existing_like = conn.execute(
        """
        SELECT id
        FROM likes
        WHERE user_id = ?
        AND post_id = ?
        """,
        (
            session["user_id"],
            post_id
        )
    ).fetchone()

    if existing_like:

        conn.execute(
            "DELETE FROM likes WHERE id = ?",
            (existing_like["id"],)
        )

    else:

        conn.execute(
            """
            INSERT INTO likes
            (user_id, post_id)
            VALUES (?, ?)
            """,
            (
                session["user_id"],
                post_id
            )
        )

        # Get the post owner so we can notify them.
        post = conn.execute(
            """
            SELECT user_id
            FROM posts
            WHERE id = ?
            """,
            (post_id,)
        ).fetchone()

        # Notify the post owner, but never notify yourself.
        if post and post["user_id"] != session["user_id"]:

            actor = conn.execute(
                """
                SELECT username
                FROM users
                WHERE id = ?
                """,
                (session["user_id"],)
            ).fetchone()

            if actor:
                notify_likes = conn.execute(
                    """
                    SELECT notify_likes
                    FROM users
                    WHERE id = ?
                    """,
                    (post["user_id"],)
                ).fetchone()

                if notify_likes and notify_likes["notify_likes"]:
                    conn.execute(
                        """
                        INSERT INTO notifications
                        (user_id, sender_id, type, message, post_id)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            post["user_id"],
                            session["user_id"],
                            "like",
                            f'{actor["username"]} liked your post.',
                            post_id
                        )
                    )

    conn.commit()

    conn.close()

    return redirect(url_for("home"))

@app.route("/search")
def search():

    query = request.args.get("q", "").strip()

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    users = []

    if query:
        users = conn.execute(
        """
        SELECT
            u.id,
            u.username,
            u.profile_picture,
            u.note,
            u.is_verified,
            u.is_blue_verified,
            u.last_seen,

            (
                SELECT MAX(m.created_at)
                FROM messages m
                WHERE
                    (m.sender_id = ? AND m.receiver_id = u.id)
                    OR
                    (m.sender_id = u.id AND m.receiver_id = ?)
            ) AS last_message_at,

            (
                SELECT m.content
                FROM messages m
                WHERE
                    (m.sender_id = ? AND m.receiver_id = u.id)
                    OR
                    (m.sender_id = u.id AND m.receiver_id = ?)
                ORDER BY m.id DESC
                LIMIT 1
            ) AS last_message_content,

            (
                SELECT COUNT(*)
                FROM story_replies sr
                JOIN stories s
                    ON s.id = sr.story_id
                WHERE
                    sr.sender_id = u.id
                    AND s.user_id = ?
                        ) AS last_message_content,

            (
                SELECT COUNT(*)
                FROM story_replies sr
                JOIN stories s
                    ON s.id = sr.story_id
                WHERE
                    sr.sender_id = u.id
                    AND s.user_id = ?
            ) AS story_reply_count,

            (
                SELECT COUNT(*)
                FROM messages m2
                WHERE
                    m2.sender_id = u.id
                    AND m2.receiver_id = ?
                    AND m2.is_read = 0
            ) AS unread_count

        FROM users u
        WHERE u.id != ?

        ORDER BY
            CASE
                WHEN last_message_at IS NULL THEN 1
                ELSE 0
            END,
            last_message_at DESC,
            u.username ASC
        """,
        (
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"]
        )
    ).fetchall()

    # Explore media shown before searching
    posts = conn.execute(
        """
        SELECT
            posts.id,
            posts.image_filename,
            posts.content,
            posts.media_type,
            users.username
        FROM posts
        JOIN users ON posts.user_id = users.id
        WHERE posts.image_filename IS NOT NULL
          AND posts.is_archived = 0
        ORDER BY posts.id DESC
        LIMIT 40
        """
    ).fetchall()

    conn.close()

    return render_template(
        "search.html",
        users=users,
        posts=posts,
        query=query
    )


@app.route("/search_users")
def search_users():

    if "user_id" not in session:
        return {"users": []}

    query = request.args.get("q", "").strip()

    if not query:
        conn = get_db()

        users = conn.execute(
            """
            SELECT
                users.id,
                users.username,
                users.name,
                users.profile_picture,
                users.is_verified,
                users.is_blue_verified,

                EXISTS(
                    SELECT 1
                    FROM follows
                    WHERE follows.follower_id = ?
                      AND follows.following_id = users.id
                ) AS is_following,

                NULL AS followed_by

            FROM users

            WHERE users.id != ?

            ORDER BY
                is_following DESC,
                users.username ASC

            LIMIT 8
            """,
            (
                session["user_id"],
                session["user_id"]
            )
        ).fetchall()

        conn.close()

        return {
            "users": [
                {
                    "id": user["id"],
                    "username": user["username"],
                    "name": user["name"],
                    "profile_picture": user["profile_picture"],
                    "is_verified": user["is_verified"],
                    "is_blue_verified": user["is_blue_verified"],
                    "is_following": bool(user["is_following"]),
                    "followed_by": user["followed_by"]
                }
                for user in users
            ]
        }

    conn = get_db()

    users = conn.execute(
        """
        SELECT
            users.id,
            users.username,
            users.name,
            users.profile_picture,
            users.is_verified,
            users.is_blue_verified,

            EXISTS(
                SELECT 1
                FROM follows
                WHERE follows.follower_id = ?
                  AND follows.following_id = users.id
            ) AS is_following,

            (
                SELECT u2.username
                FROM follows f1
                JOIN follows f2
                    ON f2.following_id = f1.follower_id
                JOIN users u2
                    ON u2.id = f1.follower_id
                WHERE f1.following_id = users.id
                  AND f2.follower_id = ?
                  AND f1.follower_id != ?
                ORDER BY f1.id ASC
                LIMIT 1
            ) AS followed_by

        FROM users

        WHERE users.username LIKE ?

        ORDER BY users.username

        LIMIT 8
        """,
        (
            session["user_id"],
            session["user_id"],
            session["user_id"],
            query + "%"
        )
    ).fetchall()

    conn.close()

    return {
        "users": [
            {
                "id": user["id"],
                "username": user["username"],
                "name": user["name"],
                "profile_picture": user["profile_picture"],
                "is_verified": user["is_verified"],
                "is_blue_verified": user["is_blue_verified"],
                "is_following": bool(user["is_following"]),
                "followed_by": user["followed_by"]
            }
            for user in users
        ]
    }



@app.route("/archive")
def archive():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    posts = conn.execute(
        """
        SELECT
            posts.id,
            posts.content,
            posts.image_filename,
            posts.media_type,
            posts.created_at,
            COUNT(likes.id) AS like_count
        FROM posts
        LEFT JOIN likes
            ON posts.id = likes.post_id
        WHERE posts.user_id = ?
        AND posts.is_archived = 1
        GROUP BY posts.id
        ORDER BY posts.id DESC
        """,
        (
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"]
        )
    ).fetchall()

    conn.close()

    return render_template(
        "archive.html",
        posts=posts
    )


@app.route("/report-post/<int:post_id>", methods=["POST"])
def report_post(post_id):

    if "user_id" not in session:
        return {"success": False, "error": "login_required"}, 401

    data = request.get_json(silent=True) or {}
    reason = str(data.get("reason", "")).strip()

    if not reason:
        return {
            "success": False,
            "error": "reason_required"
        }, 400

    conn = get_db()

    post = conn.execute(
        "SELECT id FROM posts WHERE id = ?",
        (post_id,)
    ).fetchone()

    if post is None:
        conn.close()
        return {
            "success": False,
            "error": "post_not_found"
        }, 404

    conn.execute(
        """
        INSERT OR IGNORE INTO post_reports
        (user_id, post_id, reason)
        VALUES (?, ?, ?)
        """,
        (
            session["user_id"],
            post_id,
            reason[:200]
        )
    )

    conn.commit()
    conn.close()

    return {"success": True}


@app.route("/favorite-post/<int:post_id>", methods=["POST"])
def favorite_post(post_id):

    if "user_id" not in session:
        return {"success": False, "error": "login_required"}, 401

    conn = get_db()

    existing = conn.execute(
        """
        SELECT id
        FROM post_favorites
        WHERE user_id = ?
        AND post_id = ?
        """,
        (session["user_id"], post_id)
    ).fetchone()

    if existing:
        conn.execute(
            """
            DELETE FROM post_favorites
            WHERE user_id = ?
            AND post_id = ?
            """,
            (session["user_id"], post_id)
        )
        favorited = False
    else:
        conn.execute(
            """
            INSERT INTO post_favorites (user_id, post_id)
            VALUES (?, ?)
            """,
            (session["user_id"], post_id)
        )
        favorited = True

    conn.commit()
    conn.close()

    return {"success": True, "favorited": favorited}


@app.route("/delete-post/<int:post_id>", methods=["POST"])
def delete_post(post_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    post = conn.execute(
        """
        SELECT image_filename, cover_filename, music_filename
        FROM posts
        WHERE id = ?
        AND user_id = ?
        """,
        (post_id, session["user_id"])
    ).fetchone()

    if not post:
        conn.close()
        return redirect(request.referrer or url_for(
            "profile",
            username=session.get("username")
        ))

    conn.execute(
        """
        DELETE FROM comment_likes
        WHERE comment_id IN (
            SELECT id FROM comments WHERE post_id = ?
        )
        """,
        (post_id,)
    )

    conn.execute(
        "DELETE FROM comments WHERE post_id = ?",
        (post_id,)
    )

    conn.execute(
        "DELETE FROM likes WHERE post_id = ?",
        (post_id,)
    )

    conn.execute(
        "DELETE FROM post_reports WHERE post_id = ?",
        (post_id,)
    )

    conn.execute(
        "DELETE FROM post_favorites WHERE post_id = ?",
        (post_id,)
    )

    conn.execute(
        """
        DELETE FROM posts
        WHERE id = ?
        AND user_id = ?
        """,
        (post_id, session["user_id"])
    )

    conn.commit()
    conn.close()

    import os

    for filename, folder in [
        (post["image_filename"], "static/uploads"),
        (post["cover_filename"], "static/uploads"),
        (post["music_filename"], "static/uploads/music"),
    ]:
        if filename:
            filepath = os.path.join(folder, filename)
            if os.path.isfile(filepath):
                try:
                    os.remove(filepath)
                except OSError:
                    pass

    return redirect(request.referrer or url_for(
        "profile",
        username=session.get("username")
    ))


@app.route("/toggle-like-count/<int:post_id>", methods=["POST"])
def toggle_like_count(post_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    conn.execute(
        """
        UPDATE posts
        SET hide_like_count = CASE
            WHEN hide_like_count = 1 THEN 0
            ELSE 1
        END
        WHERE id = ?
        AND user_id = ?
        """,
        (post_id, session["user_id"])
    )

    conn.commit()
    conn.close()

    return redirect(request.referrer or url_for(
        "profile",
        username=session.get("username")
    ))


@app.route("/archive/<int:post_id>", methods=["POST"])
def archive_post(post_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    conn.execute(
        """
        UPDATE posts
        SET is_archived = 1
        WHERE id = ?
        AND user_id = ?
        """,
        (post_id, session["user_id"])
    )

    conn.commit()
    conn.close()

    return redirect(request.referrer or url_for("profile",
                        username=session.get("username")))


@app.route("/unarchive/<int:post_id>", methods=["POST"])
def unarchive_post(post_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    conn.execute(
        """
        UPDATE posts
        SET is_archived = 0
        WHERE id = ?
        AND user_id = ?
        """,
        (post_id, session["user_id"])
    )

    conn.commit()
    conn.close()

    return redirect(url_for("archive"))



@app.route("/followers")
def followers_page():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    followers = conn.execute(
        """
        SELECT
            users.id,
            users.username,
            users.profile_picture,
            users.bio,
            users.is_verified,
            users.is_blue_verified
        FROM follows
        JOIN users
            ON follows.follower_id = users.id
        WHERE follows.following_id = ?
        ORDER BY follows.id DESC
        """,
        (session["user_id"],)
    ).fetchall()

    conn.close()

    return render_template(
        "followers.html",
        followers=followers
    )



@app.route("/following/<username>")
def following_page(username):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    profile_user = conn.execute(
        "SELECT id, username FROM users WHERE username = ?",
        (username,)
    ).fetchone()

    if not profile_user:
        conn.close()
        return "User not found."

    following_users = conn.execute(
        """
        SELECT
            users.id,
            users.username,
            users.profile_picture,
            users.bio,
            users.is_verified,
            users.is_blue_verified
        FROM follows
        JOIN users
            ON follows.following_id = users.id
        WHERE follows.follower_id = ?
        ORDER BY follows.id DESC
        """,
        (profile_user["id"],)
    ).fetchall()

    conn.close()

    return render_template(
        "following.html",
        profile_user=profile_user,
        following=following_users
    )


@app.route("/profile/<username>")
def profile(username):

    tab = request.args.get("tab", "posts")

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    user = conn.execute(
        """
        SELECT id, username, name, email, bio, profile_picture, note, note_created_at, is_private, is_verified, is_blue_verified, theme
        FROM users
        WHERE username = ?
        """,
        (username,)
    ).fetchone()

    if user is None:
        conn.close()
        return "User not found."

    # Notes expire after 24 hours.
    from datetime import datetime, timedelta

    if user["note"] and user["note_created_at"]:
        try:
            note_time = datetime.fromisoformat(user["note_created_at"])

            if datetime.now() - note_time >= timedelta(hours=24):
                conn.execute(
                    """
                    UPDATE users
                    SET note = NULL,
                        note_created_at = NULL
                    WHERE id = ?
                    """,
                    (user["id"],)
                )
                conn.commit()

                # Refresh the user so the expired Note disappears immediately.
                user = conn.execute(
                    """
                    SELECT id, username, name, email, bio, profile_picture,
                           note, note_created_at, is_private,
                           is_verified, is_blue_verified, theme
                    FROM users
                    WHERE id = ?
                    """,
                    (user["id"],)
                ).fetchone()

        except (ValueError, TypeError):
            pass

    # Check whether the visitor follows this account
    is_following = False
    has_pending_request = False

    if "user_id" in session and session["user_id"] != user["id"]:

        result = conn.execute(
            """
            SELECT id
            FROM follows
            WHERE follower_id = ?
            AND following_id = ?
            """,
            (
                session["user_id"],
                user["id"]
            )
        ).fetchone()

        is_following = result is not None

        # Check whether the visitor has a pending follow request
        request_result = conn.execute(
            """
            SELECT id
            FROM follow_requests
            WHERE requester_id = ?
            AND target_id = ?
            """,
            (
                session["user_id"],
                user["id"]
            )
        ).fetchone()

        has_pending_request = request_result is not None

    # The owner can always see their own posts.
    # Public accounts can be viewed normally.
    # Private accounts are visible only to the owner or followers.
    can_view_posts = (
        not user["is_private"]
        or (
            "user_id" in session
            and session["user_id"] == user["id"]
        )
        or is_following
    )

    posts = []

    if can_view_posts:

        posts = conn.execute(
            """
            SELECT
                posts.id,
                posts.content,
                posts.image_filename,
                posts.media_type,
                posts.cover_filename,
                posts.created_at,
                COUNT(likes.id) AS like_count
            FROM posts
            LEFT JOIN likes
            ON posts.id = likes.post_id
            WHERE posts.user_id = ?
            GROUP BY posts.id
            ORDER BY posts.id DESC
            """,
            (user["id"],)
        ).fetchall()

    post_count = len(posts)
    # Reels created by this profile
    user_reels = []

    if can_view_posts:
        user_reels = conn.execute(
            """
            SELECT
                id,
                user_id,
                video_filename,
                caption,
                created_at,
                music_filename,
                cover_filename
            FROM reels
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user["id"],)
        ).fetchall()
    # Reels reposted by this profile
    reposts = []

    if can_view_posts:
        reposts = conn.execute(
            """
            SELECT
                reels.id,
                reels.user_id,
                reels.video_filename,
                reels.caption,
                reels.created_at,
                users.username,
                users.profile_picture,
                users.is_verified,
                users.is_blue_verified
            FROM reel_reposts
            JOIN reels
                ON reel_reposts.reel_id = reels.id
            JOIN users
                ON reels.user_id = users.id
            WHERE reel_reposts.user_id = ?
            ORDER BY reel_reposts.id DESC
            """,
            (user["id"],)
        ).fetchall()

    repost_count = len(reposts)

    # Posts this profile has been tagged in
    tagged_posts = []

    if can_view_posts:
        tagged_posts = conn.execute(
            """
            SELECT
                posts.id,
                posts.user_id,
                posts.content,
                posts.image_filename,
                posts.media_type,
                posts.created_at,
                users.username,
                users.profile_picture,
                users.is_verified,
                users.is_blue_verified
            FROM post_tags
            JOIN posts
                ON post_tags.post_id = posts.id
            JOIN users
                ON posts.user_id = users.id
            WHERE post_tags.user_id = ?
            ORDER BY post_tags.id DESC
            """,
            (user["id"],)
        ).fetchall()

    tagged_count = len(tagged_posts)

    # Saved posts and Reels for the profile owner's Saved tab
    saved_posts = []
    saved_reels = []

    if (
        tab == "saved"
        and "user_id" in session
        and session["user_id"] == user["id"]
    ):
        saved_posts = conn.execute(
            """
            SELECT
                posts.id,
                posts.content,
                posts.image_filename,
                posts.created_at,
                users.username,
                users.profile_picture
            FROM saved_posts
            JOIN posts
                ON saved_posts.post_id = posts.id
            JOIN users
                ON posts.user_id = users.id
            WHERE saved_posts.user_id = ?
            ORDER BY saved_posts.id DESC
            """,
            (session["user_id"],)
        ).fetchall()

        saved_reels = conn.execute(
            """
            SELECT
                reels.id,
                reels.video_filename,
                reels.caption,
                reels.cover_filename,
                reels.music_filename,
                reels.created_at,
                users.username,
                users.profile_picture,
                users.is_verified,
                users.is_blue_verified
            FROM saved_reels
            JOIN reels
                ON saved_reels.reel_id = reels.id
            JOIN users
                ON reels.user_id = users.id
            WHERE saved_reels.user_id = ?
            ORDER BY saved_reels.id DESC
            """,
            (session["user_id"],)
        ).fetchall()

    # Active stories for this profile
    active_stories = conn.execute(
        """
        SELECT
            id,
            media_filename,
            media_type,
            caption,
            created_at,
            music_name,
            music_filename
        FROM stories
        WHERE user_id = ?
        AND expires_at > datetime('now', 'localtime')
        ORDER BY id ASC
        """,
        (user["id"],)
    ).fetchall()

    has_active_story = len(active_stories) > 0

    followers = conn.execute(
        """
        SELECT COUNT(*)
        FROM follows
        WHERE following_id = ?
        """,
        (user["id"],)
    ).fetchone()[0]

    following = conn.execute(
        """
        SELECT COUNT(*)
        FROM follows
        WHERE follower_id = ?
        """,
        (user["id"],)
    ).fetchone()[0]

    # Profile Highlights
    highlights = conn.execute(
        """
        SELECT
            highlights.id,
            highlights.title,
            highlights.cover_filename,
            (
                SELECT stories.media_filename
                FROM highlight_stories
                JOIN stories
                    ON highlight_stories.story_id = stories.id
                WHERE highlight_stories.highlight_id = highlights.id
                ORDER BY highlight_stories.id ASC
                LIMIT 1
            ) AS first_story_filename,
            (
                SELECT stories.media_type
                FROM highlight_stories
                JOIN stories
                    ON highlight_stories.story_id = stories.id
                WHERE highlight_stories.highlight_id = highlights.id
                ORDER BY highlight_stories.id ASC
                LIMIT 1
            ) AS first_story_type
        FROM highlights
        WHERE highlights.user_id = ?
        ORDER BY highlights.id DESC
        """,
        (user["id"],)
    ).fetchall()

    # Logged-in user's profile picture for the sidebar
    profile_picture = ""

    if "user_id" in session:
        sidebar_user = conn.execute(
            "SELECT profile_picture FROM users WHERE id = ?",
            (session["user_id"],)
        ).fetchone()

        if sidebar_user:
            profile_picture = sidebar_user["profile_picture"] or ""

    conn.close()

    return render_template(
        "profile.html",
        user=user,
        posts=posts,
        post_count=post_count,
        reposts=reposts,
        repost_count=repost_count,
        user_reels=user_reels,
        tagged_posts=tagged_posts,
        tagged_count=tagged_count,
        saved_posts=saved_posts,
        saved_reels=saved_reels,
        has_pending_request=has_pending_request,
        followers=followers,
        following=following,
        highlights=highlights,
        active_stories=active_stories,
        has_active_story=has_active_story,
        is_following=is_following,
        can_view_posts=can_view_posts,
        profile_picture=profile_picture,
        username=session.get("username", ""),
        tab=tab,
        theme=user["theme"] or "light"
    )


@app.route(
    "/follow/<int:user_id>",
    methods=["POST"]
)
def follow_user(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session["user_id"] == user_id:
        return redirect(
            url_for(
                "profile",
                username=session["username"]
            )
        )

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    target = conn.execute(
        """
        SELECT id, username, is_private
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    if not target:
        conn.close()
        return redirect(url_for("home"))

    existing_follow = conn.execute(
        """
        SELECT id
        FROM follows
        WHERE follower_id = ?
        AND following_id = ?
        """,
        (
            session["user_id"],
            user_id
        )
    ).fetchone()

    existing_request = conn.execute(
        """
        SELECT id
        FROM follow_requests
        WHERE requester_id = ?
        AND target_id = ?
        """,
        (
            session["user_id"],
            user_id
        )
    ).fetchone()

    if existing_follow:

        conn.execute(
            "DELETE FROM follows WHERE id = ?",
            (existing_follow["id"],)
        )

    elif target["is_private"]:

        if existing_request:

            conn.execute(
                "DELETE FROM follow_requests WHERE id = ?",
                (existing_request["id"],)
            )

        else:

            conn.execute(
                """
                INSERT INTO follow_requests
                (requester_id, target_id)
                VALUES (?, ?)
                """,
                (
                    session["user_id"],
                    user_id
                )
            )

            actor = conn.execute(
                """
                SELECT username
                FROM users
                WHERE id = ?
                """,
                (session["user_id"],)
            ).fetchone()

            if actor:

                conn.execute(
                    """
                    INSERT INTO notifications
                    (user_id, sender_id, type, message)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        session["user_id"],
                        "follow_request",
                        f'{actor["username"]} requested to follow you.'
                    )
                )

    else:

        conn.execute(
            """
            INSERT INTO follows
            (follower_id, following_id)
            VALUES (?, ?)
            """,
            (
                session["user_id"],
                user_id
            )
        )
        conn.execute(
            """
            INSERT INTO admin_activity_logs
            (user_id, action, target_user_id, details)
            VALUES (?, ?, ?, ?)
            """,
            (
                session["user_id"],
                "follow",
                user_id,
                "started following this user"
            )
        )

        actor = conn.execute(
            """
            SELECT username
            FROM users
            WHERE id = ?
            """,
            (session["user_id"],)
        ).fetchone()

        if actor:

            conn.execute(
                """
                INSERT INTO notifications
                (user_id, sender_id, type, message)
                VALUES (?, ?, ?, ?)
                """,
                (
                    user_id,
                    session["user_id"],
                    "follow",
                    f'{actor["username"]} started following you.'
                )
            )

    conn.commit()

    username = target["username"]

    conn.close()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return {"success": True, "username": username}

    return redirect(
        url_for(
            "profile",
            username=username
        )
    )


@app.route(
    "/follow-request/<int:requester_id>/confirm",
    methods=["POST"]
)
def confirm_follow_request(requester_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    request_row = conn.execute(
        """
        SELECT id
        FROM follow_requests
        WHERE requester_id = ?
        AND target_id = ?
        """,
        (
            requester_id,
            session["user_id"]
        )
    ).fetchone()

    if request_row:

        conn.execute(
            """
            INSERT OR IGNORE INTO follows
            (follower_id, following_id)
            VALUES (?, ?)
            """,
            (
                requester_id,
                session["user_id"]
            )
        )

        conn.execute(
            """
            DELETE FROM follow_requests
            WHERE id = ?
            """,
            (request_row["id"],)
        )

        actor = conn.execute(
            """
            SELECT username
            FROM users
            WHERE id = ?
            """,
            (session["user_id"],)
        ).fetchone()

        if actor:

            conn.execute(
                """
                INSERT INTO notifications
                (user_id, sender_id, type, message)
                VALUES (?, ?, ?, ?)
                """,
                (
                    requester_id,
                    session["user_id"],
                    "follow_accepted",
                    f'{actor["username"]} accepted your follow request.'
                )
            )

        conn.execute(
            """
            DELETE FROM notifications
            WHERE user_id = ?
            AND sender_id = ?
            AND type = 'follow_request'
            """,
            (
                session["user_id"],
                requester_id
            )
        )

    conn.commit()
    conn.close()

    return redirect(request.referrer or url_for("notifications"))


@app.route(
    "/follow-request/<int:requester_id>/delete",
    methods=["POST"]
)
def delete_follow_request(requester_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    conn.execute(
        """
        DELETE FROM follow_requests
        WHERE requester_id = ?
        AND target_id = ?
        """,
        (
            requester_id,
            session["user_id"]
        )
    )

    conn.execute(
        """
        DELETE FROM notifications
        WHERE user_id = ?
        AND sender_id = ?
        AND type = 'follow_request'
        """,
        (
            session["user_id"],
            requester_id
        )
    )

    conn.commit()
    conn.close()

    return redirect(url_for("notifications"))


@app.route("/update-note", methods=["POST"])
def update_note():

    from datetime import datetime

    if "user_id" not in session:
        return redirect(url_for("login"))

    note = request.form.get("note", "").strip()

    # Keep notes short.
    if len(note) > 60:
        note = note[:60]

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    conn.execute(
        """
        UPDATE users
        SET note = ?,
            note_created_at = ?
        WHERE id = ?
        """,
        (
            note,
            datetime.now().isoformat(),
            session["user_id"]
        )
    )

    conn.commit()
    conn.close()

    return redirect(url_for("messages"))


@app.route("/create-chat-group", methods=["POST"])
def create_chat_group():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "Login required."
        }), 401

    data = request.get_json(silent=True) or {}
    user_ids = data.get("user_ids", [])

    if not isinstance(user_ids, list):
        return jsonify({
            "success": False,
            "error": "Invalid user selection."
        }), 400

    try:
        user_ids = list({
            int(user_id)
            for user_id in user_ids
            if int(user_id) != session["user_id"]
        })
    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "error": "Invalid user selection."
        }), 400

    if not user_ids:
        return jsonify({
            "success": False,
            "error": "Select at least one person."
        }), 400

    conn = get_db()

    placeholders = ",".join("?" for _ in user_ids)

    users = conn.execute(
        f"""
        SELECT id, username
        FROM users
        WHERE id IN ({placeholders})
        ORDER BY username ASC
        """,
        user_ids
    ).fetchall()

    if len(users) != len(user_ids):
        conn.close()
        return jsonify({
            "success": False,
            "error": "One or more selected users could not be found."
        }), 400

    blocked_users = conn.execute(
        f"""
        SELECT username
        FROM users
        WHERE id IN ({placeholders})
          AND allow_messages = 0
        ORDER BY username ASC
        """,
        user_ids
    ).fetchall()

    if blocked_users:
        conn.close()
        return jsonify({
            "success": False,
            "error": "This user doesn't allow new messages."
        }), 403

    usernames = [user["username"] for user in users]

    group_name = ", ".join(usernames)

    conn.execute(
        """
        INSERT INTO chat_groups (name, creator_id)
        VALUES (?, ?)
        """,
        (group_name, session["user_id"])
    )

    group_id = conn.execute(
        "SELECT last_insert_rowid()"
    ).fetchone()[0]

    member_ids = [session["user_id"]] + user_ids

    conn.executemany(
        """
        INSERT INTO chat_group_members (group_id, user_id)
        VALUES (?, ?)
        """,
        [
            (group_id, user_id)
            for user_id in member_ids
        ]
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "group_id": group_id
    })


@app.route("/messages")
def messages():

    if "user_id" not in session:
        return redirect(url_for("login"))

    from datetime import datetime, timedelta

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    # Mark current user as active.
    now = datetime.now().isoformat()

    conn.execute(
        """
        UPDATE users
        SET last_seen = ?
        WHERE id = ?
        """,
        (now, session["user_id"])
    )

    conn.commit()

    # Current logged-in user.
    current_user = conn.execute(
        """
        SELECT
            id,
            username,
            profile_picture,
            note,
            is_verified,
            is_blue_verified,
            email_verified,
            last_seen
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

        # All other users, ordered by most recent conversation.
    users = conn.execute(
        """
        SELECT
            u.id,
            u.username,
            u.profile_picture,
            u.note,
            u.is_verified,
            u.is_blue_verified,
            u.last_seen,

            (
                SELECT MAX(m.created_at)
                FROM messages m
                WHERE
                    (
                        m.sender_id = ?
                        AND m.receiver_id = u.id
                    )
                    OR
                    (
                        m.sender_id = u.id
                        AND m.receiver_id = ?
                    )
            ) AS last_message_at,

            (
                SELECT m.content
                FROM messages m
                WHERE
                    (
                        m.sender_id = ?
                        AND m.receiver_id = u.id
                    )
                    OR
                    (
                        m.sender_id = u.id
                        AND m.receiver_id = ?
                    )
                ORDER BY m.id DESC
                LIMIT 1
            ) AS last_message_content,

            (
                SELECT COUNT(*)
                FROM story_replies sr
                JOIN stories s
                    ON s.id = sr.story_id
                WHERE
                    sr.sender_id = u.id
                    AND s.user_id = ?
            ) AS story_reply_count,

            (
                SELECT COUNT(*)
                FROM messages m2
                WHERE
                    m2.sender_id = u.id
                    AND m2.receiver_id = ?
                    AND m2.is_read = 0
            ) AS unread_count

        FROM users u

        WHERE u.id != ?

        ORDER BY
            CASE
                WHEN last_message_at IS NULL THEN 1
                ELSE 0
            END,
            last_message_at DESC,
            u.username ASC
        """,
        (
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"]
        )
    ).fetchall()

    # Group conversations for the current user.
    groups = conn.execute(
        """
        SELECT
            cg.id,
            cg.name,
            cg.creator_id,
            cg.created_at,

            (
                SELECT gm.content
                FROM chat_group_messages gm
                WHERE gm.group_id = cg.id
                ORDER BY gm.id DESC
                LIMIT 1
            ) AS last_message_content,

            (
                SELECT gm.created_at
                FROM chat_group_messages gm
                WHERE gm.group_id = cg.id
                ORDER BY gm.id DESC
                LIMIT 1
            ) AS last_message_at

        FROM chat_groups cg
        JOIN chat_group_members cgm
          ON cgm.group_id = cg.id

        WHERE cgm.user_id = ?

        ORDER BY
            CASE
                WHEN last_message_at IS NULL THEN 1
                ELSE 0
            END,
            last_message_at DESC,
            cg.created_at DESC
        """,
        (session["user_id"],)
    ).fetchall()

    # Remove Notes that are older than 24 hours.
    expiry_time = (
        datetime.now() - timedelta(hours=24)
    ).isoformat()

    conn.execute(
        """
        UPDATE users
        SET note = NULL,
            note_created_at = NULL
        WHERE note_created_at IS NOT NULL
        AND note_created_at < ?
        """,
        (expiry_time,)
    )

    conn.commit()

    # Users who currently have a Note.
    notes = conn.execute(
        """
        SELECT
            id,
            username,
            profile_picture,
            note
        FROM users
        WHERE note IS NOT NULL
        AND TRIM(note) != ''
        AND note_created_at IS NOT NULL
        AND note_created_at >= ?
        ORDER BY note_created_at DESC
        LIMIT 20
        """,
        (expiry_time,)
    ).fetchall()

    conn.close()

    # Determine online status.
    current_time = datetime.now()

    users_with_status = []

    for u in users:
        users_with_status.append({
            **dict(u),
            "is_online": (
                u["last_seen"] is not None
                and (
                    datetime.now() - datetime.fromisoformat(
                        u["last_seen"]
                    )
                ).total_seconds() < 300
            )
        })


    for user in users:

        is_online = False

        if user["last_seen"]:

            try:

                last_seen = datetime.fromisoformat(
                    user["last_seen"]
                )

                is_online = (
                    current_time - last_seen
                    <= timedelta(minutes=2)
                )

            except (ValueError, TypeError):

                is_online = False

        user_data = dict(user)
        user_data["is_online"] = is_online

        users_with_status.append(user_data)

    # Current user's status.
    current_user_data = dict(current_user)

    current_user_data["is_online"] = True

    return render_template(
        "messages.html",
        current_user=current_user_data,
        users=users_with_status,
        groups=groups,
        notes=notes
    )


@app.route("/share-post/<int:post_id>/<int:user_id>", methods=["POST"])
def share_post(post_id, user_id):

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "Login required."
        }), 401

    if user_id == session["user_id"]:
        return jsonify({
            "success": False,
            "error": "You cannot send a post to yourself."
        }), 400

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    recipient = conn.execute(
        """
        SELECT id
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    if recipient is None:
        conn.close()
        return jsonify({
            "success": False,
            "error": "User not found."
        }), 404

    post = conn.execute(
        """
        SELECT id
        FROM posts
        WHERE id = ?
        """,
        (post_id,)
    ).fetchone()

    if post is None:
        conn.close()
        return jsonify({
            "success": False,
            "error": "Post not found."
        }), 404

    message_content = f"Shared a Post: /post/{post_id}"

    conn.execute(
        """
        INSERT INTO messages
        (sender_id, receiver_id, content)
        VALUES (?, ?, ?)
        """,
        (
            session["user_id"],
            user_id,
            message_content
        )
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True
    })


@app.route("/chat/<int:user_id>", methods=["GET", "POST"])
def chat(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if user_id == session["user_id"]:
        return redirect(url_for("messages"))

    from datetime import datetime, timedelta

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    # Selected user
    other_user = conn.execute(
        """
        SELECT
            id,
            username,
            profile_picture,
            note,
            is_verified,
            is_blue_verified,
            last_seen
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    if other_user is None:
        conn.close()
        return "User not found."

    # Respect the recipient's "Allow messages" setting.
    if request.method == "POST":
        recipient_settings = conn.execute(
            """
            SELECT allow_messages
            FROM users
            WHERE id = ?
            """,
            (user_id,)
        ).fetchone()

        if recipient_settings and not recipient_settings["allow_messages"]:
            conn.close()

            return jsonify({
                "success": False,
                "error": "This user doesn't allow new messages."
            }), 403

    # Send message or voice note
    if request.method == "POST":

        # Voice note
        voice_note = request.files.get("voice_note")

        if voice_note and voice_note.filename:

            import uuid
            from werkzeug.utils import secure_filename

            filename = secure_filename(
                voice_note.filename
            )

            extension = (
                filename.rsplit(".", 1)[1].lower()
                if "." in filename
                else ""
            )

            allowed_audio = {
                "webm",
                "ogg",
                "mp3",
                "wav",
                "m4a"
            }

            if extension not in allowed_audio:

                conn.close()

                return "That audio format is not allowed."

            new_filename = (
                f"{uuid.uuid4().hex}.{extension}"
            )

            voice_folder = os.path.join(
                app.config["UPLOAD_FOLDER"],
                "voice_notes"
            )

            os.makedirs(
                voice_folder,
                exist_ok=True
            )

            voice_note.save(
                os.path.join(
                    voice_folder,
                    new_filename
                )
            )

            conn.execute(
                """
                INSERT INTO messages
                (sender_id, receiver_id, content, audio_filename)
                VALUES (?, ?, ?, ?)
                """,
                (
                    session["user_id"],
                    user_id,
                    "",
                    new_filename
                )
            )

            conn.commit()

        else:

            # Normal text message
            content = request.form.get(
                "content",
                ""
            ).strip()

            if content:

                conn.execute(
                    """
                    INSERT INTO messages
                    (sender_id, receiver_id, content)
                    VALUES (?, ?, ?)
                    """,
                    (
                        session["user_id"],
                        user_id,
                        content
                    )
                )

                conn.commit()

    # All users for the left sidebar
    users = conn.execute(
        """
        SELECT
            id,
            username,
            profile_picture,
            note,
            is_verified,
            is_blue_verified,
            last_seen
        FROM users
        WHERE id != ?
        ORDER BY username
        """,
        (session["user_id"],)
    ).fetchall()

    # Messages in this conversation
        # Mark incoming messages as read
    conn.execute(
        """
        UPDATE messages
        SET is_read = 1
        WHERE sender_id = ?
          AND receiver_id = ?
          AND is_read = 0
        """,
        (
            user_id,
            session["user_id"]
        )
    )

    conn.commit()
    chat_rows = conn.execute(
        """
        SELECT
            messages.id,
            messages.content,
            messages.audio_filename,
            messages.created_at,
            messages.is_read,
            messages.sender_id,
            users.username AS sender_username
        FROM messages
        JOIN users
            ON messages.sender_id = users.id
        WHERE
            (
                messages.sender_id = ?
                AND messages.receiver_id = ?
            )
            OR
            (
                messages.sender_id = ?
                AND messages.receiver_id = ?
            )
        ORDER BY messages.id ASC
        """,
        (
            session["user_id"],
            user_id,
            user_id,
            session["user_id"]
        )
    ).fetchall()

    # Add Reel information to shared-Reel messages
    chat_messages = []

    for row in chat_rows:

        message = dict(row)
        message["shared_reel"] = None

        content = message.get("content", "")

        if content.startswith("Shared a Reel: /reel/"):

            try:
                reel_id = int(
                    content.replace(
                        "Shared a Reel: /reel/",
                        "",
                        1
                    ).strip()
                )

                reel = conn.execute(
                    """
                    SELECT
                        reels.id,
                        reels.video_filename,
                        reels.cover_filename,
                        reels.caption,
                        reels.created_at,
                        users.username,
                        users.profile_picture,
                        users.is_verified,
                        users.is_blue_verified
                    FROM reels
                    JOIN users
                        ON reels.user_id = users.id
                    WHERE reels.id = ?
                    """,
                    (reel_id,)
                ).fetchone()

                if reel:
                    message["shared_reel"] = dict(reel)

            except (ValueError, TypeError):
                pass

        chat_messages.append(message)

    # Work out online status for sidebar users
    now = datetime.now()

    users_with_status = []

    for user in users:

        is_online = False

        if user["last_seen"]:

            try:
                last_seen = datetime.fromisoformat(
                    user["last_seen"]
                )

                is_online = (
                    now - last_seen
                    <= timedelta(minutes=2)
                )

            except (ValueError, TypeError):
                is_online = False

        data = dict(user)
        data["is_online"] = is_online

        users_with_status.append(data)

    # Selected user's online status
    selected_user = dict(other_user)
    selected_user["is_online"] = False

    if other_user["last_seen"]:

        try:
            last_seen = datetime.fromisoformat(
                other_user["last_seen"]
            )

            selected_user["is_online"] = (
                now - last_seen
                <= timedelta(minutes=2)
            )

        except (ValueError, TypeError):
            selected_user["is_online"] = False

    conn.close()

    return render_template(
        "chat.html",
        other_user=selected_user,
        users=users_with_status,
        messages=chat_messages
    )

def get_messages_sidebar_data(conn):
    from datetime import datetime, timedelta

    current_user = conn.execute(
        """
        SELECT
            id,
            username,
            profile_picture,
            note,
            is_verified,
            is_blue_verified,
            email_verified,
            last_seen
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    users = conn.execute(
        """
        SELECT
            u.id,
            u.username,
            u.profile_picture,
            u.note,
            u.is_verified,
            u.is_blue_verified,
            u.last_seen,

            (
                SELECT MAX(m.created_at)
                FROM messages m
                WHERE
                    (m.sender_id = ? AND m.receiver_id = u.id)
                    OR
                    (m.sender_id = u.id AND m.receiver_id = ?)
            ) AS last_message_at,

            (
                SELECT m.content
                FROM messages m
                WHERE
                    (m.sender_id = ? AND m.receiver_id = u.id)
                    OR
                    (m.sender_id = u.id AND m.receiver_id = ?)
                ORDER BY m.id DESC
                LIMIT 1
            ) AS last_message_content,

            (
                SELECT COUNT(*)
                FROM messages m2
                WHERE
                    m2.sender_id = u.id
                    AND m2.receiver_id = ?
                    AND m2.is_read = 0
            ) AS unread_count

        FROM users u
        WHERE u.id != ?

        ORDER BY
            CASE WHEN last_message_at IS NULL THEN 1 ELSE 0 END,
            last_message_at DESC,
            u.username ASC
        """,
        (
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"]
        )
    ).fetchall()

    groups = conn.execute(
        """
        SELECT
            cg.id,
            cg.name,
            cg.creator_id,
            cg.created_at,

            (
                SELECT gm.content
                FROM chat_group_messages gm
                WHERE gm.group_id = cg.id
                ORDER BY gm.id DESC
                LIMIT 1
            ) AS last_message_content,

            (
                SELECT gm.created_at
                FROM chat_group_messages gm
                WHERE gm.group_id = cg.id
                ORDER BY gm.id DESC
                LIMIT 1
            ) AS last_message_at

        FROM chat_groups cg

        JOIN chat_group_members cgm
          ON cgm.group_id = cg.id

        WHERE cgm.user_id = ?

        ORDER BY
            CASE WHEN last_message_at IS NULL THEN 1 ELSE 0 END,
            last_message_at DESC,
            cg.created_at DESC
        """,
        (session["user_id"],)
    ).fetchall()

    expiry_time = (
        datetime.now() - timedelta(hours=24)
    ).isoformat()

    notes = conn.execute(
        """
        SELECT
            id,
            username,
            profile_picture,
            note
        FROM users
        WHERE note IS NOT NULL
          AND TRIM(note) != ''
          AND note_created_at IS NOT NULL
          AND note_created_at >= ?
        ORDER BY note_created_at DESC
        LIMIT 20
        """,
        (expiry_time,)
    ).fetchall()

    current_time = datetime.now()

    users_with_status = []

    for user in users:

        is_online = False

        if user["last_seen"]:
            try:
                last_seen = datetime.fromisoformat(
                    user["last_seen"]
                )

                is_online = (
                    current_time - last_seen
                    <= timedelta(minutes=2)
                )

            except (ValueError, TypeError):
                pass

        user_data = dict(user)
        user_data["is_online"] = is_online

        users_with_status.append(user_data)

    current_user_data = dict(current_user)
    current_user_data["is_online"] = True

    return (
        current_user_data,
        users_with_status,
        groups,
        notes
    )
@app.route("/chat-group/<int:group_id>", methods=["GET", "POST"])
def chat_group(group_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    membership = conn.execute(
        """
        SELECT 1
        FROM chat_group_members
        WHERE group_id = ?
          AND user_id = ?
        """,
        (group_id, session["user_id"])
    ).fetchone()

    if not membership:
        conn.close()
        return "Group not found or access denied.", 404

    group = conn.execute(
        """
        SELECT id, name, creator_id, created_at
        FROM chat_groups
        WHERE id = ?
        """,
        (group_id,)
    ).fetchone()

    if not group:
        conn.close()
        return "Group not found.", 404

    if request.method == "POST":

        content = (request.form.get("content") or "").strip()

        if content:
            conn.execute(
                """
                INSERT INTO chat_group_messages
                    (group_id, sender_id, content)
                VALUES (?, ?, ?)
                """,
                (
                    group_id,
                    session["user_id"],
                    content
                )
            )

            conn.commit()

        conn.close()

        return redirect(
            url_for("chat_group", group_id=group_id)
        )

    members = conn.execute(
        """
        SELECT
            u.id,
            u.username,
            u.profile_picture,
            u.is_verified,
            u.is_blue_verified
        FROM chat_group_members gm
        JOIN users u
          ON u.id = gm.user_id
        WHERE gm.group_id = ?
        ORDER BY
            CASE WHEN u.id = ? THEN 0 ELSE 1 END,
            u.username ASC
        """,
        (group_id, session["user_id"])
    ).fetchall()

    group_messages = conn.execute(
        """
        SELECT
            gm.id,
            gm.group_id,
            gm.sender_id,
            gm.content,
            gm.created_at,
            gm.audio_filename,
            gm.is_read,
            u.username AS sender_username,
            u.profile_picture AS sender_profile_picture,
            u.is_verified AS sender_is_verified,
            u.is_blue_verified AS sender_is_blue_verified
        FROM chat_group_messages gm
        JOIN users u
          ON u.id = gm.sender_id
        WHERE gm.group_id = ?
        ORDER BY gm.id ASC
        """,
        (group_id,)
    ).fetchall()

    current_user, users, groups, notes = get_messages_sidebar_data(conn)

    conn.close()

    return render_template(
        "chat_group.html",
        group=group,
        members=members,
        group_messages=group_messages,
        current_user=current_user,
        users=users,
        groups=groups,
        notes=notes
    )


@app.route("/chat-panel/<int:user_id>")
def chat_panel(user_id):

    from datetime import datetime, timedelta

    if "user_id" not in session:
        return redirect(url_for("login"))

    if user_id == session["user_id"]:
        return "", 400

    conn = get_db()

    other_user = conn.execute(
        """
        SELECT
            id,
            username,
            profile_picture,
            note,
            is_verified,
            is_blue_verified,
            last_seen
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    if other_user is None:
        conn.close()
        return "", 404

    conn.execute(
        """
        UPDATE messages
        SET is_read = 1
        WHERE sender_id = ?
          AND receiver_id = ?
          AND is_read = 0
        """,
        (
            user_id,
            session["user_id"]
        )
    )

    conn.commit()

    chat_rows = conn.execute(
        """
        SELECT
            messages.id,
            messages.content,
            messages.audio_filename,
            messages.created_at,
            messages.is_read,
            messages.sender_id,
            users.username AS sender_username
        FROM messages
        JOIN users
            ON messages.sender_id = users.id
        WHERE
            (
                messages.sender_id = ?
                AND messages.receiver_id = ?
            )
            OR
            (
                messages.sender_id = ?
                AND messages.receiver_id = ?
            )
        ORDER BY messages.id ASC
        """,
        (
            session["user_id"],
            user_id,
            user_id,
            session["user_id"]
        )
    ).fetchall()

    chat_messages = []

    for row in chat_rows:

        message = dict(row)
        message["shared_reel"] = None

        content = message.get("content", "")

        if content.startswith("Shared a Reel: /reel/"):

            try:
                reel_id = int(
                    content.replace(
                        "Shared a Reel: /reel/",
                        "",
                        1
                    ).strip()
                )

                reel = conn.execute(
                    """
                    SELECT
                        reels.id,
                        reels.video_filename,
                        reels.cover_filename,
                        reels.caption,
                        reels.created_at,
                        users.username,
                        users.profile_picture,
                        users.is_verified,
                        users.is_blue_verified
                    FROM reels
                    JOIN users
                        ON reels.user_id = users.id
                    WHERE reels.id = ?
                    """,
                    (reel_id,)
                ).fetchone()

                if reel:
                    message["shared_reel"] = dict(reel)

            except (ValueError, TypeError):
                pass

        chat_messages.append(message)

    now = datetime.now()

    selected_user = dict(other_user)
    selected_user["is_online"] = False

    if other_user["last_seen"]:

        try:
            last_seen = datetime.fromisoformat(
                other_user["last_seen"]
            )

            selected_user["is_online"] = (
                now - last_seen
                <= timedelta(minutes=2)
            )

        except (ValueError, TypeError):
            selected_user["is_online"] = False

    conn.close()

    return render_template(
        "chat-panel.html",
        other_user=selected_user,
        messages=chat_messages
    )


@app.route("/call/<int:call_id>")
def call_page(call_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    call = conn.execute(
        """
        SELECT
            calls.id,
            calls.caller_id,
            calls.receiver_id,
            calls.call_type,
            calls.status,
            caller.username AS caller_username,
            receiver.username AS receiver_username
        FROM calls
        JOIN users AS caller
            ON calls.caller_id = caller.id
        JOIN users AS receiver
            ON calls.receiver_id = receiver.id
        WHERE calls.id = ?
        """,
        (call_id,)
    ).fetchone()

    conn.close()

    if not call:
        return "Call not found", 404

    if session["user_id"] not in (
        call["caller_id"],
        call["receiver_id"]
    ):
        return "Unauthorized", 403

    return render_template(
        "call.html",
        call=dict(call),
        current_user_id=session["user_id"]
    )


@app.route("/api/calls", methods=["POST"])
def create_call():

    if "user_id" not in session:
        return jsonify({"error": "Not logged in"}), 401

    data = request.get_json(silent=True) or {}

    receiver_id = data.get("receiver_id")
    call_type = data.get("call_type")

    if not receiver_id or call_type not in ("audio", "video"):
        return jsonify({"error": "Invalid call data"}), 400

    if int(receiver_id) == session["user_id"]:
        return jsonify({"error": "You cannot call yourself"}), 400

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    receiver = conn.execute(
        "SELECT id FROM users WHERE id = ?",
        (receiver_id,)
    ).fetchone()

    if receiver is None:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    cursor = conn.execute(
        """
        INSERT INTO calls
        (caller_id, receiver_id, call_type, status)
        VALUES (?, ?, ?, 'ringing')
        """,
        (
            session["user_id"],
            int(receiver_id),
            call_type
        )
    )

    conn.commit()

    call_id = cursor.lastrowid

    conn.close()

    return jsonify({
        "success": True,
        "call_id": call_id
    })


@app.route("/api/calls/incoming", methods=["GET"])
def incoming_calls():

    if "user_id" not in session:
        return jsonify({"error": "Not logged in"}), 401

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    rows = conn.execute(
        """
        SELECT
            calls.id,
            calls.caller_id,
            calls.receiver_id,
            calls.call_type,
            calls.status,
            users.username AS caller_username,
            users.profile_picture AS caller_profile_picture
        FROM calls
        JOIN users
            ON calls.caller_id = users.id
        WHERE
            calls.receiver_id = ?
            AND calls.status = 'ringing'
        ORDER BY calls.id DESC
        """,
        (session["user_id"],)
    ).fetchall()

    conn.close()

    return jsonify([
        {
            "id": row["id"],
            "caller_id": row["caller_id"],
            "receiver_id": row["receiver_id"],
            "call_type": row["call_type"],
            "status": row["status"],
            "caller_username": row["caller_username"],
            "caller_profile_picture": row["caller_profile_picture"]
        }
        for row in rows
    ])


@app.route("/api/calls/<int:call_id>/status", methods=["POST"])
def update_call_status(call_id):

    if "user_id" not in session:
        return jsonify({"error": "Not logged in"}), 401

    data = request.get_json(silent=True) or {}
    status = data.get("status")

    allowed_statuses = {
        "accepted",
        "rejected",
        "ended"
    }

    if status not in allowed_statuses:
        return jsonify({"error": "Invalid call status"}), 400

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    call = conn.execute(
        """
        SELECT caller_id, receiver_id
        FROM calls
        WHERE id = ?
        """,
        (call_id,)
    ).fetchone()

    if call is None:
        conn.close()
        return jsonify({"error": "Call not found"}), 404

    if session["user_id"] not in (
        call["caller_id"],
        call["receiver_id"]
    ):
        conn.close()
        return jsonify({"error": "Not allowed"}), 403

    conn.execute(
        """
        UPDATE calls
        SET status = ?
        WHERE id = ?
        """,
        (status, call_id)
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "call_id": call_id,
        "status": status
    })


@app.route("/api/calls/<int:call_id>/signal", methods=["POST"])
def save_call_signal(call_id):

    if "user_id" not in session:
        return jsonify({"error": "Not logged in"}), 401

    data = request.get_json(silent=True) or {}

    signal_type = data.get("type")
    signal_data = data.get("data")

    if signal_type not in ("offer", "answer"):
        return jsonify({"error": "Invalid signal type"}), 400

    if not signal_data:
        return jsonify({"error": "Missing signal data"}), 400

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    call = conn.execute(
        """
        SELECT caller_id, receiver_id
        FROM calls
        WHERE id = ?
        """,
        (call_id,)
    ).fetchone()

    if call is None:
        conn.close()
        return jsonify({"error": "Call not found"}), 404

    if session["user_id"] not in (
        call["caller_id"],
        call["receiver_id"]
    ):
        conn.close()
        return jsonify({"error": "Not allowed"}), 403

    if signal_type == "offer":
        conn.execute(
            """
            UPDATE calls
            SET offer = ?
            WHERE id = ?
            """,
            (signal_data, call_id)
        )
    else:
        conn.execute(
            """
            UPDATE calls
            SET answer = ?
            WHERE id = ?
            """,
            (signal_data, call_id)
        )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True
    })


@app.route("/api/calls/<int:call_id>/signal", methods=["GET"])
def get_call_signal(call_id):

    if "user_id" not in session:
        return jsonify({"error": "Not logged in"}), 401

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    call = conn.execute(
        """
        SELECT
            caller_id,
            receiver_id,
            offer,
            answer,
            status
        FROM calls
        WHERE id = ?
        """,
        (call_id,)
    ).fetchone()

    conn.close()

    if call is None:
        return jsonify({"error": "Call not found"}), 404

    if session["user_id"] not in (
        call["caller_id"],
        call["receiver_id"]
    ):
        return jsonify({"error": "Not allowed"}), 403

    return jsonify({
        "offer": call["offer"],
        "answer": call["answer"],
        "status": call["status"]
    })


@app.route("/api/calls/<int:call_id>/candidates", methods=["POST"])
def add_call_candidate(call_id):

    if "user_id" not in session:
        return jsonify({"error": "Not logged in"}), 401

    data = request.get_json(silent=True) or {}
    candidate = data.get("candidate")

    if not candidate:
        return jsonify({"error": "Missing candidate"}), 400

    candidate_json = json.dumps(candidate)

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    call = conn.execute(
        """
        SELECT caller_id, receiver_id
        FROM calls
        WHERE id = ?
        """,
        (call_id,)
    ).fetchone()

    if call is None:
        conn.close()
        return jsonify({"error": "Call not found"}), 404

    if session["user_id"] not in (
        call["caller_id"],
        call["receiver_id"]
    ):
        conn.close()
        return jsonify({"error": "Not allowed"}), 403

    conn.execute(
        """
        INSERT INTO call_candidates
        (call_id, user_id, candidate)
        VALUES (?, ?, ?)
        """,
        (
            call_id,
            session["user_id"],
            candidate_json
        )
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True
    })


@app.route("/api/calls/<int:call_id>/candidates", methods=["GET"])
def get_call_candidates(call_id):

    if "user_id" not in session:
        return jsonify({"error": "Not logged in"}), 401

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    call = conn.execute(
        """
        SELECT caller_id, receiver_id
        FROM calls
        WHERE id = ?
        """,
        (call_id,)
    ).fetchone()

    if call is None:
        conn.close()
        return jsonify({"error": "Call not found"}), 404

    if session["user_id"] not in (
        call["caller_id"],
        call["receiver_id"]
    ):
        conn.close()
        return jsonify({"error": "Not allowed"}), 403

    rows = conn.execute(
        """
        SELECT id, user_id, candidate
        FROM call_candidates
        WHERE call_id = ?
          AND user_id != ?
        ORDER BY id ASC
        """,
        (
            call_id,
            session["user_id"]
        )
    ).fetchall()

    conn.close()

    return jsonify([
        {
            "id": row["id"],
            "user_id": row["user_id"],
            "candidate": json.loads(row["candidate"])
        }
        for row in rows
    ])


@app.route("/admin/verify/<int:user_id>", methods=["POST"])
def admin_verify(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin is None or not admin["is_admin"]:
        conn.close()
        return "Access denied", 403

    conn.execute(
        "UPDATE users SET is_blue_verified = 1 WHERE id = ?",
        (user_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("admin"))
@app.route("/admin/unverify/<int:user_id>", methods=["POST"])
def admin_unverify(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin is None or not admin["is_admin"]:
        conn.close()
        return "Access denied", 403

    conn.execute(
        "UPDATE users SET is_blue_verified = 0 WHERE id = ?",
        (user_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("admin"))



@app.route("/admin/suspend/<int:user_id>", methods=["POST"])
def admin_suspend(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin is None or not admin["is_admin"]:
        conn.close()
        return "Access denied", 403

    duration = request.form.get("duration", "1h")

    from datetime import datetime, timedelta

    durations = {
        "10m": timedelta(minutes=10),
        "1h": timedelta(hours=1),
        "1d": timedelta(days=1),
        "7d": timedelta(days=7),
        "30d": timedelta(days=30)
    }

    if duration not in durations:
        conn.close()
        return "Invalid suspension duration", 400

    suspended_until = datetime.now() + durations[duration]

    conn.execute(
        "UPDATE users SET suspended_until = ? WHERE id = ?",
        (suspended_until.isoformat(), user_id)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("admin"))

@app.route("/admin/users/<int:user_id>/archive-posts", methods=["POST"])
def admin_archive_all_posts(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    try:
        admin = conn.execute(
            "SELECT is_admin FROM users WHERE id = ?",
            (session["user_id"],)
        ).fetchone()

        if admin is None or not admin["is_admin"]:
            return "Access denied", 403

        target = conn.execute(
            "SELECT id, username, is_admin FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

        if target is None:
            return "User not found", 404

        if target["is_admin"]:
            return "Admin accounts cannot be modified from this panel.", 400

        conn.execute(
            """
            UPDATE posts
            SET is_archived = 1
            WHERE user_id = ?
            """,
            (user_id,)
        )

        conn.execute(
            """
            INSERT INTO admin_activity_logs
            (user_id, action, details, target_user_id, created_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                session["user_id"],
                "posts_archived",
                f"Archived all posts for @{target['username']}",
                user_id
            )
        )

        conn.commit()

    except Exception as exc:
        conn.rollback()
        return f"Post archive failed: {exc}", 500

    finally:
        conn.close()

    return redirect(url_for("admin"))


@app.route("/admin/users/<int:user_id>/delete-reels", methods=["POST"])
def admin_delete_all_reels(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    try:
        admin = conn.execute(
            "SELECT is_admin FROM users WHERE id = ?",
            (session["user_id"],)
        ).fetchone()

        if admin is None or not admin["is_admin"]:
            return "Access denied", 403

        target = conn.execute(
            "SELECT id, username, is_admin FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

        if target is None:
            return "User not found", 404

        if target["is_admin"]:
            return "Admin accounts cannot be modified from this panel.", 400

        reel_files = []

        for row in conn.execute(
            """
            SELECT video_filename, music_filename, cover_filename
            FROM reels
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchall():
            for key in ("video_filename", "music_filename", "cover_filename"):
                if row[key]:
                    reel_files.append(row[key])

        reel_ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM reels WHERE user_id = ?",
                (user_id,)
            ).fetchall()
        ]

        if reel_ids:
            placeholders = ",".join("?" for _ in reel_ids)

            conn.execute(
                f"""
                DELETE FROM reel_comment_likes
                WHERE comment_id IN (
                    SELECT id FROM reel_comments
                    WHERE reel_id IN ({placeholders})
                )
                """,
                reel_ids
            )

            conn.execute(
                f"DELETE FROM reel_comments WHERE reel_id IN ({placeholders})",
                reel_ids
            )

            conn.execute(
                f"DELETE FROM reel_likes WHERE reel_id IN ({placeholders})",
                reel_ids
            )

            conn.execute(
                f"DELETE FROM reel_not_interested WHERE reel_id IN ({placeholders})",
                reel_ids
            )

            conn.execute(
                f"DELETE FROM reel_reports WHERE reel_id IN ({placeholders})",
                reel_ids
            )

            conn.execute(
                f"DELETE FROM reel_reposts WHERE reel_id IN ({placeholders})",
                reel_ids
            )

            conn.execute(
                f"DELETE FROM reel_views WHERE reel_id IN ({placeholders})",
                reel_ids
            )

            conn.execute(
                f"DELETE FROM saved_reels WHERE reel_id IN ({placeholders})",
                reel_ids
            )

            conn.execute(
                f"DELETE FROM notifications WHERE reel_id IN ({placeholders})",
                reel_ids
            )

            conn.execute(
                f"DELETE FROM reels WHERE id IN ({placeholders})",
                reel_ids
            )

        conn.execute(
            """
            INSERT INTO admin_activity_logs
            (user_id, action, details, target_user_id, created_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                session["user_id"],
                "reels_deleted",
                f"Deleted all Reels for @{target['username']}",
                user_id
            )
        )

        conn.commit()

    except Exception as exc:
        conn.rollback()
        return f"Reel deletion failed: {exc}", 500

    finally:
        conn.close()

    media_paths = []

    for filename in reel_files:
        media_paths.append(Path("static/uploads/reels") / filename)
        media_paths.append(Path("static/uploads/reels/covers") / filename)

    for path in media_paths:
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass

    return redirect(url_for("admin"))


@app.route("/admin/users/<int:user_id>/delete-highlights", methods=["POST"])
def admin_delete_all_highlights(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    try:
        admin = conn.execute(
            "SELECT is_admin FROM users WHERE id = ?",
            (session["user_id"],)
        ).fetchone()

        if admin is None or not admin["is_admin"]:
            return "Access denied", 403

        target = conn.execute(
            "SELECT id, username, is_admin FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

        if target is None:
            return "User not found", 404

        if target["is_admin"]:
            return "Admin accounts cannot be modified from this panel.", 400

        highlight_files = [
            row["cover_filename"]
            for row in conn.execute(
                "SELECT cover_filename FROM highlights WHERE user_id = ?",
                (user_id,)
            ).fetchall()
            if row["cover_filename"]
        ]

        highlight_ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM highlights WHERE user_id = ?",
                (user_id,)
            ).fetchall()
        ]

        if highlight_ids:
            placeholders = ",".join("?" for _ in highlight_ids)

            conn.execute(
                f"""
                DELETE FROM highlight_stories
                WHERE highlight_id IN ({placeholders})
                """,
                highlight_ids
            )

            conn.execute(
                f"""
                DELETE FROM highlights
                WHERE id IN ({placeholders})
                """,
                highlight_ids
            )

        conn.execute(
            """
            INSERT INTO admin_activity_logs
            (user_id, action, details, target_user_id, created_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                session["user_id"],
                "highlights_deleted",
                f"Deleted all Story Highlights for @{target['username']}",
                user_id
            )
        )

        conn.commit()

    except Exception as exc:
        conn.rollback()
        return f"Highlight deletion failed: {exc}", 500

    finally:
        conn.close()

    media_paths = []

    for filename in highlight_files:
        media_paths.append(Path("static/uploads/stories") / filename)

    for path in media_paths:
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass

    return redirect(url_for("admin"))


@app.route("/admin/delete/<int:user_id>", methods=["POST"])
def admin_delete_user(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    try:
        admin = conn.execute(
            "SELECT is_admin FROM users WHERE id = ?",
            (session["user_id"],)
        ).fetchone()

        if admin is None or not admin["is_admin"]:
            return "Access denied", 403

        if user_id == session["user_id"]:
            return "You cannot delete your own admin account.", 400

        target = conn.execute(
            "SELECT id, username, is_admin, profile_picture FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

        if target is None:
            return "User not found", 404

        if target["is_admin"]:
            return "Admin accounts cannot be deleted from this panel.", 400

        # Collect owned media before removing database records.
        post_files = [
            row["image_filename"]
            for row in conn.execute(
                "SELECT image_filename FROM posts WHERE user_id = ?",
                (user_id,)
            ).fetchall()
            if row["image_filename"]
        ]

        reel_files = []
        for row in conn.execute(
            "SELECT video_filename, music_filename, cover_filename FROM reels WHERE user_id = ?",
            (user_id,)
        ).fetchall():
            for key in ("video_filename", "music_filename", "cover_filename"):
                if row[key]:
                    reel_files.append(row[key])

        story_files = []
        for row in conn.execute(
            "SELECT media_filename, music_filename FROM stories WHERE user_id = ?",
            (user_id,)
        ).fetchall():
            for key in ("media_filename", "music_filename"):
                if row[key]:
                    story_files.append(row[key])

        highlight_files = [
            row["cover_filename"]
            for row in conn.execute(
                "SELECT cover_filename FROM highlights WHERE user_id = ?",
                (user_id,)
            ).fetchall()
            if row["cover_filename"]
        ]

        profile_file = target["profile_picture"]

        # Find groups created by this user.
        group_ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM chat_groups WHERE creator_id = ?",
                (user_id,)
            ).fetchall()
        ]

        # Remove rows that depend on this user's posts.
        post_ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM posts WHERE user_id = ?",
                (user_id,)
            ).fetchall()
        ]

        if post_ids:
            placeholders = ",".join("?" for _ in post_ids)
            conn.execute(
                f"DELETE FROM comment_likes WHERE comment_id IN "
                f"(SELECT id FROM comments WHERE post_id IN ({placeholders}))",
                post_ids
            )
            conn.execute(
                f"DELETE FROM comments WHERE post_id IN ({placeholders})",
                post_ids
            )
            conn.execute(
                f"DELETE FROM likes WHERE post_id IN ({placeholders})",
                post_ids
            )
            conn.execute(
                f"DELETE FROM post_favorites WHERE post_id IN ({placeholders})",
                post_ids
            )
            conn.execute(
                f"DELETE FROM post_reports WHERE post_id IN ({placeholders})",
                post_ids
            )
            conn.execute(
                f"DELETE FROM post_tags WHERE post_id IN ({placeholders})",
                post_ids
            )
            conn.execute(
                f"DELETE FROM reposts WHERE post_id IN ({placeholders})",
                post_ids
            )
            conn.execute(
                f"DELETE FROM saved_posts WHERE post_id IN ({placeholders})",
                post_ids
            )
            conn.execute(
                f"DELETE FROM notifications WHERE post_id IN ({placeholders})",
                post_ids
            )
            conn.execute(
                f"DELETE FROM stories WHERE source_post_id IN ({placeholders})",
                post_ids
            )

        # Remove this user's comments and comment likes.
        conn.execute(
            "DELETE FROM comment_likes WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM comments WHERE user_id = ?",
            (user_id,)
        )

        # Remove this user's Reel data and dependent records.
        reel_ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM reels WHERE user_id = ?",
                (user_id,)
            ).fetchall()
        ]

        if reel_ids:
            placeholders = ",".join("?" for _ in reel_ids)

            conn.execute(
                f"DELETE FROM reel_comment_likes WHERE comment_id IN "
                f"(SELECT id FROM reel_comments WHERE reel_id IN ({placeholders}))",
                reel_ids
            )
            conn.execute(
                f"DELETE FROM reel_comments WHERE reel_id IN ({placeholders})",
                reel_ids
            )
            conn.execute(
                f"DELETE FROM reel_likes WHERE reel_id IN ({placeholders})",
                reel_ids
            )
            conn.execute(
                f"DELETE FROM reel_not_interested WHERE reel_id IN ({placeholders})",
                reel_ids
            )
            conn.execute(
                f"DELETE FROM reel_reports WHERE reel_id IN ({placeholders})",
                reel_ids
            )
            conn.execute(
                f"DELETE FROM reel_reposts WHERE reel_id IN ({placeholders})",
                reel_ids
            )
            conn.execute(
                f"DELETE FROM reel_views WHERE reel_id IN ({placeholders})",
                reel_ids
            )
            conn.execute(
                f"DELETE FROM saved_reels WHERE reel_id IN ({placeholders})",
                reel_ids
            )
            conn.execute(
                f"DELETE FROM notifications WHERE reel_id IN ({placeholders})",
                reel_ids
            )

        # Remove story relationships and this user's stories.
        story_ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM stories WHERE user_id = ?",
                (user_id,)
            ).fetchall()
        ]

        if story_ids:
            placeholders = ",".join("?" for _ in story_ids)
            conn.execute(
                f"DELETE FROM highlight_stories WHERE story_id IN ({placeholders})",
                story_ids
            )
            conn.execute(
                f"DELETE FROM story_mentions WHERE story_id IN ({placeholders})",
                story_ids
            )
            conn.execute(
                f"DELETE FROM story_reactions WHERE story_id IN ({placeholders})",
                story_ids
            )
            conn.execute(
                f"DELETE FROM story_replies WHERE story_id IN ({placeholders})",
                story_ids
            )
            conn.execute(
                f"DELETE FROM story_views WHERE story_id IN ({placeholders})",
                story_ids
            )

        # Remove call candidates belonging to calls involving this user.
        conn.execute(
            """DELETE FROM call_candidates
               WHERE call_id IN (
                   SELECT id FROM calls
                   WHERE caller_id = ? OR receiver_id = ?
               )""",
            (user_id, user_id)
        )

        # Remove this user's activity and relationships.
        conn.execute(
            "DELETE FROM blocked_users WHERE blocker_id = ? OR blocked_id = ?",
            (user_id, user_id)
        )
        conn.execute(
            "DELETE FROM follows WHERE follower_id = ? OR following_id = ?",
            (user_id, user_id)
        )
        conn.execute(
            "DELETE FROM call_candidates WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM calls WHERE caller_id = ? OR receiver_id = ?",
            (user_id, user_id)
        )
        conn.execute(
            "DELETE FROM messages WHERE sender_id = ? OR receiver_id = ?",
            (user_id, user_id)
        )
        conn.execute(
            "DELETE FROM notifications WHERE user_id = ? OR sender_id = ?",
            (user_id, user_id)
        )
        conn.execute(
            "DELETE FROM login_activity WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM post_favorites WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM post_reports WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM likes WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM reposts WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM saved_posts WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM reel_likes WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM reel_not_interested WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM reel_reports WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM reel_reposts WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM reel_views WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM saved_reels WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM post_tags WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM story_mentions WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM story_reactions WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM story_views WHERE viewer_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM story_replies WHERE sender_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM reel_drafts WHERE user_id = ?",
            (user_id,)
        )

        # Remove group messages/membership. Delete groups created by the user.
        if group_ids:
            placeholders = ",".join("?" for _ in group_ids)
            conn.execute(
                f"DELETE FROM chat_group_messages WHERE group_id IN ({placeholders})",
                group_ids
            )
            conn.execute(
                f"DELETE FROM chat_group_members WHERE group_id IN ({placeholders})",
                group_ids
            )
            conn.execute(
                f"DELETE FROM chat_groups WHERE id IN ({placeholders})",
                group_ids
            )

        conn.execute(
            "DELETE FROM chat_group_messages WHERE sender_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM chat_group_members WHERE user_id = ?",
            (user_id,)
        )

        # Remove Highlights owned by the user and their story links.
        highlight_ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM highlights WHERE user_id = ?",
                (user_id,)
            ).fetchall()
        ]

        if highlight_ids:
            placeholders = ",".join("?" for _ in highlight_ids)
            conn.execute(
                f"DELETE FROM highlight_stories WHERE highlight_id IN ({placeholders})",
                highlight_ids
            )

        conn.execute(
            "DELETE FROM highlights WHERE user_id = ?",
            (user_id,)
        )

        # Preserve audit history but remove references to the deleted account.
        conn.execute(
            "UPDATE admin_activity_logs SET target_user_id = NULL WHERE target_user_id = ?",
            (user_id,)
        )
        conn.execute(
            "UPDATE admin_activity_logs SET user_id = NULL WHERE user_id = ?",
            (user_id,)
        )

        # Remove owned content.
        conn.execute(
            "DELETE FROM posts WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM reels WHERE user_id = ?",
            (user_id,)
        )
        conn.execute(
            "DELETE FROM stories WHERE user_id = ?",
            (user_id,)
        )

        # Finally remove the account itself.
        conn.execute(
            "DELETE FROM users WHERE id = ?",
            (user_id,)
        )

        conn.commit()

    except Exception as exc:
        conn.rollback()
        return f"Account deletion failed: {exc}", 500

    finally:
        conn.close()

    # Database deletion succeeded; clean the user's owned media files.
    media_paths = []

    for filename in post_files:
        media_paths.append(Path("static/uploads") / filename)

    for filename in reel_files:
        media_paths.append(Path("static/uploads/reels") / filename)
        media_paths.append(Path("static/uploads/reels/covers") / filename)

    for filename in story_files:
        media_paths.append(Path("static/uploads/stories") / filename)
        media_paths.append(Path("static/uploads/story_music") / filename)

    for filename in highlight_files:
        media_paths.append(Path("static/uploads/stories") / filename)

    if profile_file:
        media_paths.append(Path("static/uploads/profile") / profile_file)

    # Remove private voice-note files owned by this account.
    voice_files = []
    for row in conn.execute(
        "SELECT audio_filename FROM messages WHERE sender_id = ? AND audio_filename IS NOT NULL",
        (user_id,)
    ).fetchall():
        voice_files.append(row["audio_filename"])

    for row in conn.execute(
        "SELECT audio_filename FROM chat_group_messages WHERE sender_id = ? AND audio_filename IS NOT NULL",
        (user_id,)
    ).fetchall():
        voice_files.append(row["audio_filename"])

    for filename in voice_files:
        media_paths.append(Path("static/uploads/voice_notes") / filename)

    for media_path in media_paths:
        try:
            media_path.unlink(missing_ok=True)
        except OSError:
            pass

    return redirect(url_for("admin"))


@app.route("/admin/deactivate/<int:user_id>", methods=["POST"])
def admin_deactivate(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin is None or not admin["is_admin"]:
        conn.close()
        return "Access denied", 403

    if user_id == session["user_id"]:
        conn.close()
        return "You cannot deactivate your own admin account.", 400

    conn.execute(
        "UPDATE users SET is_deactivated = 1 WHERE id = ?",
        (user_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("admin"))


@app.route("/admin/reactivate/<int:user_id>", methods=["POST"])
def admin_reactivate(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin is None or not admin["is_admin"]:
        conn.close()
        return "Access denied", 403

    conn.execute(
        "UPDATE users SET is_deactivated = 0 WHERE id = ?",
        (user_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("admin"))


@app.route("/admin/unsuspend/<int:user_id>", methods=["POST"])
def admin_unsuspend(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin is None or not admin["is_admin"]:
        conn.close()
        return "Access denied", 403

    conn.execute(
        "UPDATE users SET suspended_until = NULL WHERE id = ?",
        (user_id,)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("admin"))


@app.route("/admin/users/<int:user_id>/followers")
def admin_manage_followers(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin_user = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin_user is None or not admin_user["is_admin"]:
        conn.close()
        return "Access denied", 403

    target_user = conn.execute(
        """
        SELECT id, username, email
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    if target_user is None:
        conn.close()
        return "User not found", 404

    followers = conn.execute(
        """
        SELECT users.id, users.username, users.email
        FROM users
        INNER JOIN follows
            ON follows.follower_id = users.id
        WHERE follows.following_id = ?
        ORDER BY users.username COLLATE NOCASE
        """,
        (user_id,)
    ).fetchall()

    available_users = conn.execute(
        """
        SELECT id, username, email
        FROM users
        WHERE id != ?
        AND id NOT IN (
            SELECT follower_id
            FROM follows
            WHERE following_id = ?
        )
        ORDER BY username COLLATE NOCASE
        """,
        (user_id, user_id)
    ).fetchall()

    conn.close()

    return render_template(
        "admin-followers.html",
        target_user=target_user,
        followers=followers,
        available_users=available_users
    )


@app.route(
    "/admin/users/<int:user_id>/followers/add",
    methods=["POST"]
)
def admin_add_followers(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin_user = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin_user is None or not admin_user["is_admin"]:
        conn.close()
        return "Access denied", 403

    target_user = conn.execute(
        "SELECT id, username FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()

    if target_user is None:
        conn.close()
        return "User not found", 404

    follower_ids = request.form.getlist("follower_ids")

    for follower_id in follower_ids:

        try:
            follower_id = int(follower_id)
        except (TypeError, ValueError):
            continue

        if follower_id == user_id:
            continue

        conn.execute(
            """
            INSERT OR IGNORE INTO follows
            (follower_id, following_id)
            VALUES (?, ?)
            """,
            (follower_id, user_id)
        )

    conn.commit()
    conn.close()

    return redirect(
                url_for(
            "admin_manage_followers",
            user_id=user_id
        )
    )

@app.route("/admin/users/<int:user_id>/username", methods=["POST"])
def admin_change_username(user_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin_user = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin_user is None or not admin_user["is_admin"]:
        conn.close()
        return "Access denied", 403

    target = conn.execute(
        "SELECT id, username FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()

    if target is None:
        conn.close()
        return "User not found", 404

    new_username = (request.form.get("username") or "").strip().lower()

    if not new_username:
        conn.close()
        return redirect(url_for("admin"))

    if not new_username.startswith("@"):
        clean_username = new_username
    else:
        clean_username = new_username[1:]

    if not clean_username:
        conn.close()
        return redirect(url_for("admin"))

    existing = conn.execute(
        "SELECT id FROM users WHERE username = ? AND id != ?",
        (clean_username, user_id)
    ).fetchone()

    if existing:
        conn.close()
        return redirect(url_for("admin"))

    old_username = target["username"]

    conn.execute(
        "UPDATE users SET username = ? WHERE id = ?",
        (clean_username, user_id)
    )

    conn.execute(
        """
        INSERT INTO admin_activity_logs
        (user_id, action, details, target_user_id, created_at)
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (
            session["user_id"],
            "username_changed",
            f"Changed @{old_username} to @{clean_username}",
            user_id
        )
    )

    conn.commit()
    conn.close()

    return redirect(url_for("admin"))


@app.route("/admin/announcements", methods=["POST"])
def admin_send_announcement():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin_user = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin_user is None or not admin_user["is_admin"]:
        conn.close()
        return "Access denied", 403

    title = request.form.get("title", "").strip()
    message = request.form.get("message", "").strip()

    if not title or not message:
        conn.close()
        return redirect(url_for("admin"))

    announcement = f"{title}: {message}"

    recipients = conn.execute(
        """
        SELECT id
        FROM users
        WHERE COALESCE(notify_announcements, 1) = 1
        """
    ).fetchall()

    for recipient in recipients:
        conn.execute(
            """
            INSERT INTO notifications
            (user_id, sender_id, type, message)
            VALUES (?, ?, ?, ?)
            """,
            (
                recipient["id"],
                session["user_id"],
                "announcement",
                announcement
            )
        )

    conn.commit()
    conn.close()

    return redirect(url_for("admin", announcement_sent=len(recipients)))


@app.route("/admin/reports")
def admin_reports():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    admin_user = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if admin_user is None or not admin_user["is_admin"]:
        conn.close()
        return "Access denied", 403

    post_reports = conn.execute(
        """
        SELECT
            pr.id,
            pr.created_at,
            pr.reason,
            reporter.username AS reporter_username,
            owner.username AS owner_username,
            p.id AS post_id,
            p.content,
            p.image_filename,
            p.media_type
        FROM post_reports pr
        JOIN users AS reporter
            ON reporter.id = pr.user_id
        JOIN posts AS p
            ON p.id = pr.post_id
        JOIN users AS owner
            ON owner.id = p.user_id
        ORDER BY pr.created_at DESC
        """
    ).fetchall()

    reel_reports = conn.execute(
        """
        SELECT
            rr.id,
            rr.created_at,
            rr.reason,
            reporter.username AS reporter_username,
            owner.username AS owner_username,
            r.id AS reel_id,
            r.caption,
            r.video_filename,
            r.cover_filename
        FROM reel_reports rr
        JOIN users AS reporter
            ON reporter.id = rr.user_id
        JOIN reels AS r
            ON r.id = rr.reel_id
        JOIN users AS owner
            ON owner.id = r.user_id
        ORDER BY rr.created_at DESC
        """
    ).fetchall()

    conn.close()

    reports = []

    for report in post_reports:
        reports.append({
            "id": report["id"],
            "type": "Post",
            "created_at": report["created_at"],
            "reporter_username": report["reporter_username"],
            "owner_username": report["owner_username"],
            "content_id": report["post_id"],
            "content": report["content"],
            "reason": "Report",
            "media_type": report["media_type"],
            "media_filename": report["image_filename"]
        })

    for report in reel_reports:
        reports.append({
            "id": report["id"],
            "type": "Reel",
            "created_at": report["created_at"],
            "reporter_username": report["reporter_username"],
            "owner_username": report["owner_username"],
            "content_id": report["reel_id"],
            "content": report["caption"],
            "reason": report["reason"],
            "media_type": "video",
            "media_filename": report["cover_filename"] or report["video_filename"]
        })

    reports.sort(
        key=lambda item: item["created_at"] or "",
        reverse=True
    )

    return render_template(
        "admin_reports.html",
        reports=reports
    )


@app.route("/admin")
def admin():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        "SELECT is_admin FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if user is None or not user["is_admin"]:
        conn.close()
        return "Access denied", 403

    users = conn.execute(
        """
        SELECT id, username, email, profile_picture, is_private, is_verified,
               is_blue_verified, is_admin, suspended_until,
               is_deactivated, last_seen, name, bio, email_verified
        FROM users
        ORDER BY id DESC
        """
    ).fetchall()
    activities = conn.execute(
        """
        SELECT
            admin_activity_logs.id,
            admin_activity_logs.action,
            admin_activity_logs.details,
            admin_activity_logs.created_at,
            actor.username AS actor_username,
            target.username AS target_username
        FROM admin_activity_logs
        LEFT JOIN users AS actor
            ON actor.id = admin_activity_logs.user_id
        LEFT JOIN users AS target
            ON target.id = admin_activity_logs.target_user_id
        ORDER BY admin_activity_logs.id DESC
        LIMIT 50
        """
    ).fetchall()

    post_reports = conn.execute(
        """
        SELECT
            pr.id,
            pr.created_at,
            pr.reason,
            reporter.username AS reporter_username,
            owner.username AS owner_username,
            p.id AS post_id,
            p.content,
            p.media_type
        FROM post_reports pr
        JOIN users AS reporter
            ON reporter.id = pr.user_id
        JOIN posts AS p
            ON p.id = pr.post_id
        JOIN users AS owner
            ON owner.id = p.user_id
        ORDER BY pr.created_at DESC
        """
    ).fetchall()

    reel_reports = conn.execute(
        """
        SELECT
            rr.id,
            rr.created_at,
            rr.reason,
            reporter.username AS reporter_username,
            owner.username AS owner_username,
            r.id AS reel_id,
            r.caption
        FROM reel_reports rr
        JOIN users AS reporter
            ON reporter.id = rr.user_id
        JOIN reels AS r
            ON r.id = rr.reel_id
        JOIN users AS owner
            ON owner.id = r.user_id
        ORDER BY rr.created_at DESC
        """
    ).fetchall()

    reports = []

    for report in post_reports:
        reports.append({
            "id": report["id"],
            "type": "Post",
            "created_at": report["created_at"],
            "reporter_username": report["reporter_username"],
            "owner_username": report["owner_username"],
            "content_id": report["post_id"],
            "content": report["content"],
            "reason": report["reason"] or "Report"
        })

    for report in reel_reports:
        reports.append({
            "id": report["id"],
            "type": "Reel",
            "created_at": report["created_at"],
            "reporter_username": report["reporter_username"],
            "owner_username": report["owner_username"],
            "content_id": report["reel_id"],
            "content": report["caption"],
            "reason": report["reason"]
        })

    reports.sort(
        key=lambda item: item["created_at"] or "",
        reverse=True
    )

    active_users = conn.execute(
        """
        SELECT
            id,
            username,
            name,
            profile_picture,
            last_seen
        FROM users
        WHERE is_deactivated = 0
          AND last_seen IS NOT NULL
          AND last_seen >= datetime('now', '-5 minutes')
        ORDER BY last_seen DESC
        LIMIT 20
        """
    ).fetchall()

    recent_logins = conn.execute(
        """
        SELECT
            la.username,
            la.login_time,
            la.device,
            la.ip_address
        FROM login_activity AS la
        ORDER BY la.id DESC
        LIMIT 12
        """
    ).fetchall()

    announcement_history = conn.execute(
        """
        SELECT
            message,
            created_at,
            COUNT(*) AS recipient_count
        FROM notifications
        WHERE type = 'announcement'
        GROUP BY message, created_at
        ORDER BY created_at DESC
        LIMIT 12
        """
    ).fetchall()

    verified_users = conn.execute(
        """
        SELECT
            id,
            username,
            name,
            profile_picture,
            is_blue_verified,
            is_verified
        FROM users
        ORDER BY is_blue_verified DESC, username ASC
        """
    ).fetchall()

    growth = {
        "posts_day": conn.execute(
            "SELECT COUNT(*) FROM posts WHERE datetime(created_at) >= datetime('now', '-1 day')"
        ).fetchone()[0],
        "posts_week": conn.execute(
            "SELECT COUNT(*) FROM posts WHERE datetime(created_at) >= datetime('now', '-7 days')"
        ).fetchone()[0],
        "posts_month": conn.execute(
            "SELECT COUNT(*) FROM posts WHERE datetime(created_at) >= datetime('now', '-30 days')"
        ).fetchone()[0],

        "reels_day": conn.execute(
            "SELECT COUNT(*) FROM reels WHERE datetime(created_at) >= datetime('now', '-1 day')"
        ).fetchone()[0],
        "reels_week": conn.execute(
            "SELECT COUNT(*) FROM reels WHERE datetime(created_at) >= datetime('now', '-7 days')"
        ).fetchone()[0],
        "reels_month": conn.execute(
            "SELECT COUNT(*) FROM reels WHERE datetime(created_at) >= datetime('now', '-30 days')"
        ).fetchone()[0],

        "stories_day": conn.execute(
            "SELECT COUNT(*) FROM stories WHERE datetime(created_at) >= datetime('now', '-1 day')"
        ).fetchone()[0],
        "stories_week": conn.execute(
            "SELECT COUNT(*) FROM stories WHERE datetime(created_at) >= datetime('now', '-7 days')"
        ).fetchone()[0],
        "stories_month": conn.execute(
            "SELECT COUNT(*) FROM stories WHERE datetime(created_at) >= datetime('now', '-30 days')"
        ).fetchone()[0]
    }

    metrics = {
        "users": conn.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0],
        "posts": conn.execute(
            "SELECT COUNT(*) FROM posts"
        ).fetchone()[0],
        "reels": conn.execute(
            "SELECT COUNT(*) FROM reels"
        ).fetchone()[0],
        "stories": conn.execute(
            "SELECT COUNT(*) FROM stories"
        ).fetchone()[0],
        "comments": conn.execute(
            "SELECT COUNT(*) FROM comments"
        ).fetchone()[0],
        "messages": conn.execute(
            "SELECT COUNT(*) FROM messages"
        ).fetchone()[0],
        "reports": conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM post_reports) +
                (SELECT COUNT(*) FROM reel_reports)
            """
        ).fetchone()[0],
        "calls": conn.execute(
            "SELECT COUNT(*) FROM calls"
        ).fetchone()[0]
    }

    conn.close()

    return render_template(
        "admin.html",
        users=users,
        activities=activities,
        metrics=metrics,
        reports=reports,
        active_users=active_users,
        recent_logins=recent_logins,
        announcement_history=announcement_history,
        verified_users=verified_users,
        growth=growth
    )


@app.route("/music")
def music_library():
    if "user_id" not in session:
        return redirect(url_for("login"))

    music_library = get_frameup_music_library()

    return render_template(
        "music_library.html",
        music_library=music_library
    )


@app.route("/story-editor", methods=["GET"])
def story_editor():
    if "user_id" not in session:
        return redirect(url_for("login"))

    temp_filename = request.args.get("file")
    media_type = request.args.get("type")

    if not temp_filename or media_type not in ("image", "video"):
        return redirect(url_for("home"))

    temp_path = os.path.join(
        "static/uploads/stories",
        temp_filename
    )

    if not os.path.exists(temp_path):
        return redirect(url_for("home"))

    return render_template(
        "story_editor.html",
        temp_filename=temp_filename,
        media_type=media_type,
        media_url=url_for(
            "static",
            filename="uploads/stories/" + temp_filename
        ),
        music_library=get_frameup_music_library()
    )


@app.route("/stories", methods=["GET", "POST"])
def stories():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    # Optional Reel to open directly from a profile repost
    requested_reel = request.args.get("reel", "").strip()

    if request.method == "POST":

        # Story editor submission
        temp_filename = request.form.get("story_temp")

        if temp_filename:
            caption = request.form.get("caption", "").strip()

            overlay_text = request.form.get("overlay_text", "").strip()
            text_color = request.form.get("text_color", "#ffffff").strip()

            try:
                text_size = int(request.form.get("text_size", 28))
            except (TypeError, ValueError):
                text_size = 28

            text_size = max(12, min(text_size, 100))

            text_position = request.form.get(
                "text_position",
                "center"
            ).strip()

            if text_position not in ("top", "center", "bottom"):
                text_position = "center"

            music_name = request.form.get(
                "music_name",
                ""
            ).strip()

            # Automatically connect the selected music name
            # to the matching file in the FrameUp music library.
            music_filename = ""

            if music_name:
                music_library = get_frameup_music_library()

                if music_name not in music_library:
                    conn.close()
                    return "Invalid music selection.", 400

                music_filename = music_library[music_name]["filename"]

            filter_name = request.form.get(
                "filter_name",
                "none"
            ).strip()

            temp_path = os.path.join(
                "static/uploads/stories",
                temp_filename
            )

            if not os.path.exists(temp_path):
                conn.close()
                return "Story file could not be found."

            extension = temp_filename.rsplit(".", 1)[-1].lower()

            image_extensions = {
                "png", "jpg", "jpeg", "gif"
            }

            if extension in image_extensions:
                media_type = "image"
            else:
                media_type = "video"

            from datetime import datetime, timedelta

            expires_at = datetime.now() + timedelta(hours=24)

            conn.execute(
                """
                INSERT INTO stories
                (
                    user_id,
                    media_filename,
                    media_type,
                    caption,
                    expires_at,
                    overlay_text,
                    text_color,
                    text_size,
                    text_position,
                    music_name,
                    filter_name,
                    music_filename
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session["user_id"],
                    temp_filename,
                    media_type,
                    caption,
                    expires_at.isoformat(),
                    overlay_text,
                    text_color,
                    text_size,
                    text_position,
                    music_name,
                    filter_name,
                    music_filename
                )
            )

            conn.commit()
            conn.close()

            return redirect(url_for("home"))

        media = request.files.get("media")
        caption = request.form.get("caption", "").strip()

        if not media or not media.filename:
            conn.close()
            return "Please choose a photo or video."

        allowed = {
            "png", "jpg", "jpeg", "gif",
            "mp4", "webm", "mov", "m4v"
        }

        extension = media.filename.rsplit(".", 1)[-1].lower()

        if extension not in allowed:
            conn.close()
            return "Unsupported file type."

        image_extensions = {
            "png", "jpg", "jpeg", "gif"
        }

        if extension in image_extensions:
            media_type = "image"
        else:
            media_type = "video"

        filename = str(uuid.uuid4()) + "." + extension

        os.makedirs("static/uploads/stories", exist_ok=True)

        media.save(
            os.path.join(
                "static/uploads/stories",
                filename
            )
        )

        # The uploaded file is only temporary at this stage.
        # Do NOT insert it into the stories table yet.
        # The story is inserted after the user finishes editing.

        conn.close()

        return redirect(url_for(
            "story_editor",
            file=filename,
            type=media_type
        ))


    story_list = conn.execute(
        """
        SELECT
            stories.id,
            stories.media_filename,
            stories.media_type,
            stories.caption,
            stories.created_at,
            users.username,
            users.is_blue_verified,
            users.is_verified,
            stories.music_name,
            stories.music_filename
        FROM stories
        JOIN users
        ON stories.user_id = users.id
        WHERE stories.expires_at > datetime('now', 'localtime')
        ORDER BY stories.id DESC
        """
    ).fetchall()

    conn.close()

    return render_template(
        "stories.html",
        stories=story_list
    )


@app.route("/reel/<int:reel_id>/like", methods=["POST"])
def like_reel(reel_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    existing = conn.execute(
        """
        SELECT id
        FROM reel_likes
        WHERE user_id = ?
        AND reel_id = ?
        """,
        (session["user_id"], reel_id)
    ).fetchone()

    if existing:
        conn.execute(
            """
            DELETE FROM reel_likes
            WHERE user_id = ?
            AND reel_id = ?
            """,
            (session["user_id"], reel_id)
        )
    else:
        conn.execute(
            """
            INSERT INTO reel_likes
            (user_id, reel_id, created_at)
            VALUES (?, ?, ?)
            """,
            (
                session["user_id"],
                reel_id,
                __import__("datetime").datetime.now().isoformat()
            )
        )

    conn.commit()
    conn.close()

    return redirect(url_for("reels"))


@app.route("/reel/<int:reel_id>/repost", methods=["POST"])
def repost_reel(reel_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    existing = conn.execute(
        """
        SELECT id
        FROM reel_reposts
        WHERE user_id = ?
        AND reel_id = ?
        """,
        (session["user_id"], reel_id)
    ).fetchone()

    if existing:
        conn.execute(
            """
            DELETE FROM reel_reposts
            WHERE user_id = ?
            AND reel_id = ?
            """,
            (session["user_id"], reel_id)
        )
    else:
        conn.execute(
            """
            INSERT INTO reel_reposts
            (user_id, reel_id)
            VALUES (?, ?)
            """,
            (session["user_id"], reel_id)
        )

    conn.commit()
    conn.close()

    return redirect(url_for("reels"))


@app.route("/post/add-to-story/<int:post_id>", methods=["POST"])
def add_post_to_story(post_id):

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "Login required."
        }), 401

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    post = conn.execute(
        """
        SELECT
            id,
            user_id,
            content,
            image_filename,
            media_type
        FROM posts
        WHERE id = ?
        AND is_archived = 0
        """,
        (post_id,)
    ).fetchone()

    if post is None:
        conn.close()
        return jsonify({
            "success": False,
            "error": "Post not found."
        }), 404

    if not post["image_filename"]:
        conn.close()
        return jsonify({
            "success": False,
            "error": "This post has no media to add to a story."
        }), 400

    source_path = os.path.join(
        app.config["UPLOAD_FOLDER"],
        post["image_filename"]
    )

    if not os.path.exists(source_path):
        conn.close()
        return jsonify({
            "success": False,
            "error": "Post media could not be found."
        }), 404

    story_folder = os.path.join(
        app.static_folder,
        "uploads",
        "stories"
    )

    os.makedirs(story_folder, exist_ok=True)

    import uuid
    from pathlib import Path as FilePath
    from datetime import datetime, timedelta

    original_name = FilePath(post["image_filename"])
    extension = original_name.suffix.lower()

    story_filename = (
        "shared_post_" +
        uuid.uuid4().hex +
        extension
    )

    story_path = os.path.join(
        story_folder,
        story_filename
    )

    try:
        import shutil
        shutil.copy2(source_path, story_path)
    except Exception as error:
        conn.close()
        return jsonify({
            "success": False,
            "error": "Could not prepare the post for your story."
        }), 500

    expires_at = datetime.now() + timedelta(hours=24)

    conn.execute(
        """
        INSERT INTO stories
        (
            user_id,
            media_filename,
            media_type,
            caption,
            expires_at,
            overlay_text,
            text_color,
            text_size,
            text_position,
            music_name,
            filter_name,
            music_filename,
            source_post_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session["user_id"],
            story_filename,
            post["media_type"],
            "",
            expires_at.isoformat(),
            "",
            "#ffffff",
            28,
            "center",
            "",
            "none",
            None,
            post_id
        )
    )

    story_id = conn.execute(
        "SELECT last_insert_rowid()"
    ).fetchone()[0]

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "story_id": story_id
    })


@app.route("/post/share-users")
def post_share_users():
    if "user_id" not in session:
        return {"users": []}

    q = request.args.get("q", "").strip()

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    if q:
        users = conn.execute(
            """
            SELECT id, username, profile_picture,
                   is_verified, is_blue_verified
            FROM users
            WHERE id != ?
              AND username LIKE ?
            ORDER BY username COLLATE NOCASE
            LIMIT 20
            """,
            (session["user_id"], "%" + q + "%")
        ).fetchall()
    else:
        users = conn.execute(
            """
            SELECT id, username, profile_picture,
                   is_verified, is_blue_verified
            FROM users
            WHERE id != ?
            ORDER BY username COLLATE NOCASE
            LIMIT 12
            """,
            (session["user_id"],)
        ).fetchall()

    conn.close()

    return {
        "users": [dict(user) for user in users]
    }


@app.route("/reel/share-users")
def reel_share_users():
    if "user_id" not in session:
        return {"error": "login required"}, 401

    q = request.args.get("q", "").strip()

    conn = get_db()

    if q:
        users = conn.execute(
            """
            SELECT
                id,
                username,
                profile_picture,
                is_verified,
                is_blue_verified
            FROM users
            WHERE id != ?
            AND username LIKE ?
            ORDER BY username COLLATE NOCASE
            LIMIT 20
            """,
            (
                session["user_id"],
                "%" + q + "%"
            )
        ).fetchall()

    else:
        users = conn.execute(
            """
            SELECT
                id,
                username,
                profile_picture,
                is_verified,
                is_blue_verified
            FROM users
            WHERE id != ?
            ORDER BY username COLLATE NOCASE
            LIMIT 12
            """,
            (
                session["user_id"],
            )
        ).fetchall()

    conn.close()

    return {
        "users": [dict(user) for user in users]
    }


@app.route("/reel/<int:reel_id>/share", methods=["POST"])
def share_reel(reel_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    reel = conn.execute(
        """
        SELECT reels.id, reels.user_id, users.username
        FROM reels
        JOIN users ON reels.user_id = users.id
        WHERE reels.id = ?
        """,
        (reel_id,)
    ).fetchone()

    if reel is None:
        conn.close()
        return "Reel not found.", 404

    receiver_id = request.form.get("receiver_id")

    if not receiver_id:
        conn.close()
        return redirect(url_for("reels"))

    receiver = conn.execute(
        "SELECT id FROM users WHERE id = ?",
        (receiver_id,)
    ).fetchone()

    if receiver is None:
        conn.close()
        return redirect(url_for("reels"))

    conn.execute(
        """
        INSERT INTO messages
        (sender_id, receiver_id, content, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (
            session["user_id"],
            receiver_id,
            f"Shared a Reel: /reel/{reel_id}",
            __import__("datetime").datetime.now().isoformat()
        )
    )

    conn.commit()
    conn.close()

    return redirect(url_for("reels"))


@app.route("/reel/<int:reel_id>/not-interested", methods=["POST"])
def reel_not_interested(reel_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    reel = conn.execute(
    """
    SELECT id, user_id
    FROM reels
    WHERE id = ?
    """,
    (reel_id,)
    ).fetchone()

    if reel is None:
        conn.close()
        return "Reel not found.", 404
    comment_settings = conn.execute(
        """
        SELECT allow_comments
        FROM users
        WHERE id = ?
        """,
        (reel["user_id"],)
    ).fetchone()

    if comment_settings and not comment_settings["allow_comments"]:
        conn.close()
        return "This user doesn't allow comments.", 403

    conn.execute(
        """
        INSERT OR IGNORE INTO reel_not_interested
        (user_id, reel_id)
        VALUES (?, ?)
        """,
        (
            session["user_id"],
            reel_id
        )
    )

    conn.commit()
    conn.close()

    return redirect(url_for("reels"))


@app.route("/reel/<int:reel_id>/report", methods=["POST"])
def report_reel(reel_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    reason = request.form.get(
        "reason",
        ""
    ).strip()

    if not reason:
        return "A reason is required to submit a report.", 400

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    reel = conn.execute(
        "SELECT id FROM reels WHERE id = ?",
        (reel_id,)
    ).fetchone()

    if reel is None:
        conn.close()
        return "Reel not found.", 404

    conn.execute(
        """
        INSERT OR IGNORE INTO reel_reports
        (user_id, reel_id, reason)
        VALUES (?, ?, ?)
        """,
        (
            session["user_id"],
            reel_id,
            reason[:100]
        )
    )

    conn.commit()
    conn.close()

    return redirect(url_for("reels"))


@app.route("/reel/<int:reel_id>/comment", methods=["POST"])
def comment_reel(reel_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    content = request.form.get("content", "").strip()

    if not content:
        return redirect(url_for("reels"))

    if len(content) > 300:
        content = content[:300]

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    reel = conn.execute(
        "SELECT id FROM reels WHERE id = ?",
        (reel_id,)
    ).fetchone()

    if reel is None:
        conn.close()
        return "Reel not found.", 404

    conn.execute(
        """
        INSERT INTO reel_comments
        (user_id, reel_id, content, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (
            session["user_id"],
            reel_id,
            content,
            __import__("datetime").datetime.now().isoformat()
        )
    )

    # FRAMEUP — REEL COMMENT NOTIFICATION
    actor = conn.execute(
        """
        SELECT username
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    if actor and reel["user_id"] != session["user_id"]:
        conn.execute(
            """
            INSERT INTO notifications
            (user_id, sender_id, type, message, reel_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                reel["user_id"],
                session["user_id"],
                "reel_comment",
                f'{actor["username"]} commented on your Reel.',
                reel["id"]
            )
        )

    conn.commit()
    conn.close()

    return redirect(url_for("reels"))


@app.route("/reel/<int:reel_id>/comments")
def get_reel_comments(reel_id):

    if "user_id" not in session:
        return {"error": "login required"}, 401

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    comments = conn.execute(
        """
        SELECT
            reel_comments.id,
            reel_comments.content,
            reel_comments.created_at,
            users.username,
            users.profile_picture,
            users.is_verified,
            users.is_blue_verified,

            (
                SELECT COUNT(*)
                FROM reel_comment_likes
                WHERE reel_comment_likes.comment_id = reel_comments.id
            ) AS like_count,

            EXISTS (
                SELECT 1
                FROM reel_comment_likes
                WHERE reel_comment_likes.comment_id = reel_comments.id
                AND reel_comment_likes.user_id = ?
            ) AS user_liked

        FROM reel_comments
        JOIN users
        ON reel_comments.user_id = users.id
        WHERE reel_comments.reel_id = ?
        ORDER BY reel_comments.id DESC
        """,
        (session["user_id"], reel_id)
    ).fetchall()

    conn.close()

    return {
        "comments": [dict(comment) for comment in comments]
    }


# FRAMEUP — REEL COMMENT REPLY ROUTE
@app.route("/reel/comment/<int:comment_id>/reply", methods=["POST"])
def reply_to_reel_comment(comment_id):

    if "user_id" not in session:
        return {"success": False, "message": "Please log in first."}, 401

    content = request.form.get("content", "").strip()

    if not content:
        return {"success": False, "message": "Reply cannot be empty."}, 400

    if len(content) > 300:
        content = content[:300]

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    parent = conn.execute(
        """
        SELECT id, reel_id, user_id
        FROM reel_comments
        WHERE id = ?
        """,
        (comment_id,)
    ).fetchone()

    if parent is None:
        conn.close()
        return {"success": False, "message": "Comment not found."}, 404

    conn.execute(
        """
        INSERT INTO reel_comments
        (user_id, reel_id, content, parent_id, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            session["user_id"],
            parent["reel_id"],
            content,
            comment_id,
            __import__("datetime").datetime.now().isoformat()
        )
    )

    # FRAMEUP — REEL REPLY NOTIFICATION
    actor = conn.execute(
        """
        SELECT username
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    if actor and parent["user_id"] != session["user_id"]:
        conn.execute(
            """
            INSERT INTO notifications
            (user_id, sender_id, type, message, reel_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                parent["user_id"],
                session["user_id"],
                "reel_reply",
                f'{actor["username"]} replied to your Reel comment.',
                parent["reel_id"]
            )
        )

    conn.commit()

    reply_id = conn.execute(
        "SELECT last_insert_rowid()"
    ).fetchone()[0]

    conn.close()

    return {
        "success": True,
        "reply_id": reply_id,
        "parent_id": comment_id,
        "message": "Reply posted."
    }


@app.route("/reel/comment/<int:comment_id>/like", methods=["POST"])
def like_reel_comment(comment_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    comment = conn.execute(
        """
        SELECT id, reel_id
        FROM reel_comments
        WHERE id = ?
        """,
        (comment_id,)
    ).fetchone()

    if comment is None:
        conn.close()
        return "Comment not found.", 404

    existing = conn.execute(
        """
        SELECT id
        FROM reel_comment_likes
        WHERE user_id = ?
        AND comment_id = ?
        """,
        (session["user_id"], comment_id)
    ).fetchone()

    if existing:

        conn.execute(
            """
            DELETE FROM reel_comment_likes
            WHERE user_id = ?
            AND comment_id = ?
            """,
            (session["user_id"], comment_id)
        )

    else:

        conn.execute(
            """
            INSERT INTO reel_comment_likes
            (user_id, comment_id)
            VALUES (?, ?)
            """,
            (session["user_id"], comment_id)
        )

    conn.commit()
    conn.close()

    return redirect(url_for("reels"))

# FRAMEUP — OPEN REEL DRAFT
@app.route("/create/reel/draft/<int:draft_id>")
def open_reel_draft(draft_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    draft = conn.execute(
        """
        SELECT
            id,
            video_filename,
            caption,
            cover_filename,
            music_filename,
            music_start,
            music_end
        FROM reel_drafts
        WHERE id = ?
          AND user_id = ?
        """,
        (draft_id, session["user_id"])
    ).fetchone()

    conn.close()

    if draft is None:
        return redirect(url_for("reel_drafts"))

    music_library = get_frameup_music_library()

    return render_template(
        "create_reel.html",
        music_library=music_library,
        draft=draft
    )


@app.route("/create/reel")
def create_reel():
    if "user_id" not in session:
        return redirect(url_for("login"))

    music_library = get_frameup_music_library()

    return render_template(
        "create_reel.html",
        music_library=music_library
    )


@app.route("/reel/<int:reel_id>/save", methods=["POST"])
def save_reel(reel_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    existing = conn.execute(
        """
        SELECT id
        FROM saved_reels
        WHERE user_id = ?
        AND reel_id = ?
        """,
        (
            session["user_id"],
            reel_id
        )
    ).fetchone()

    if existing:
        conn.execute(
            """
            DELETE FROM saved_reels
            WHERE user_id = ?
            AND reel_id = ?
            """,
            (
                session["user_id"],
                reel_id
            )
        )
    else:
        conn.execute(
            """
            INSERT OR IGNORE INTO saved_reels
            (
                user_id,
                reel_id
            )
            VALUES (?, ?)
            """,
            (
                session["user_id"],
                reel_id
            )
        )

    conn.commit()
    conn.close()

    return redirect(
        url_for(
            "reels",
            reel=reel_id
        )
    )



@app.route("/reel/<int:reel_id>/view", methods=["POST"])
def record_reel_view(reel_id):

    if "user_id" not in session:
        return {"success": False}, 401

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    reel = conn.execute(
        "SELECT id FROM reels WHERE id = ?",
        (reel_id,)
    ).fetchone()

    if reel is None:
        conn.close()
        return {"success": False}, 404

    conn.execute(
        """
        INSERT OR IGNORE INTO reel_views
        (user_id, reel_id)
        VALUES (?, ?)
        """,
        (
            session["user_id"],
            reel_id
        )
    )

    conn.commit()
    conn.close()

    return {"success": True}


# FRAMEUP — SAVE REEL DRAFT ROUTE
@app.route("/reels/draft", methods=["POST"])
def save_reel_draft():

    if "user_id" not in session:
        return {
            "success": False,
            "message": "Please log in first."
        }, 401

    video = request.files.get("video")

    if not video or not video.filename:
        return {
            "success": False,
            "message": "Please choose a video."
        }, 400

    extension = (
        video.filename.rsplit(".", 1)[-1].lower()
        if "." in video.filename
        else ""
    )

    allowed = {"mp4", "webm", "mov", "m4v"}

    if extension not in allowed:
        return {
            "success": False,
            "message": "Unsupported video format."
        }, 400

    caption = request.form.get(
        "caption",
        ""
    ).strip()

    music_name = request.form.get(
        "music_name",
        ""
    ).strip()

    music_start = request.form.get(
        "music_start",
        ""
    ).strip()

    music_end = request.form.get(
        "music_end",
        ""
    ).strip()

    original_volume = request.form.get(
        "original_volume",
        "100"
    ).strip()

    music_volume = request.form.get(
        "music_volume",
        "100"
    ).strip()

    music_start_value = None
    music_end_value = None
    try:
        original_volume_value = float(original_volume) / 100
        music_volume_value = float(music_volume) / 100
    except ValueError:
        return {
            "success": False,
            "message": "Invalid audio volume."
        }, 400

    original_volume_value = max(
        0.0,
        min(1.0, original_volume_value)
    )

    music_volume_value = max(
        0.0,
        min(1.0, music_volume_value)
    )

    if music_name and music_start and music_end:
        try:
            music_start_value = float(music_start)
            music_end_value = float(music_end)
        except ValueError:
            return {
                "success": False,
                "message": "Invalid music timing."
            }, 400

        if music_start_value < 0 or music_end_value <= music_start_value:
            return {
                "success": False,
                "message": "Invalid music start or end time."
            }, 400

    cover_data = request.form.get(
        "cover_data",
        ""
    ).strip()

    music_filename = ""

    if music_name:
        music_library = get_frameup_music_library()

        if music_name not in music_library:
            return {
                "success": False,
                "message": "Invalid music selection."
            }, 400

        music_filename = music_library[
            music_name
        ]["filename"]

    filename = (
        str(uuid.uuid4()) +
        "." +
        extension
    )

    os.makedirs(
        "static/uploads/reels/drafts",
        exist_ok=True
    )

    video.save(
        os.path.join(
            "static/uploads/reels/drafts",
            filename
        )
    )

    cover_filename = None

    if cover_data.startswith(
        "data:image/jpeg;base64,"
    ):

        import base64

        try:

            cover_bytes = base64.b64decode(
                cover_data.split(",", 1)[1],
                validate=True
            )

            if cover_bytes[:2] == b"\xff\xd8":

                cover_filename = (
                    str(uuid.uuid4()) +
                    ".jpg"
                )

                cover_dir = (
                    "static/uploads/reels/covers"
                )

                os.makedirs(
                    cover_dir,
                    exist_ok=True
                )

                with open(
                    os.path.join(
                        cover_dir,
                        cover_filename
                    ),
                    "wb"
                ) as cover_file:

                    cover_file.write(
                        cover_bytes
                    )

        except Exception:
            cover_filename = None

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    cursor = conn.execute(
        """
        INSERT INTO reel_drafts
        (
            user_id,
            video_filename,
            caption,
            cover_filename,
            music_filename,
            music_start,
            music_end,
            original_volume,
            music_volume
        )
        VALUES (?, ?, ?, ?, ?, ?, ?,?,?)
        """,
        (
            session["user_id"],
            filename,
            caption,
            cover_filename,
             music_filename,
             music_start_value,
             music_end_value,
             original_volume_value,
             music_volume_value
        )
    )

    conn.commit()

    draft_id = cursor.lastrowid

    conn.close()

    return {
        "success": True,
        "draft_id": draft_id,
        "message": "Reel draft saved."
    }


# FRAMEUP — REEL DRAFTS PAGE
@app.route("/reels/drafts")
def reel_drafts():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    drafts = conn.execute(
        """
        SELECT
            id,
            video_filename,
            caption,
            cover_filename,
            music_filename,
            created_at,
            updated_at
        FROM reel_drafts
        WHERE user_id = ?
        ORDER BY id DESC
        """,
        (session["user_id"],)
    ).fetchall()

    conn.close()

    return render_template(
        "reel_drafts.html",
        drafts=drafts
    )


# FRAMEUP — UPDATE REEL DRAFT
@app.route("/reels/draft/<int:draft_id>/update", methods=["POST"])
def update_reel_draft(draft_id):

    if "user_id" not in session:
        return {
            "success": False,
            "message": "Please log in first."
        }, 401

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    draft = conn.execute(
        """
        SELECT
            id,
            video_filename,
            cover_filename,
            music_filename,
            music_start,
            music_end
        FROM reel_drafts
        WHERE id = ?
          AND user_id = ?
        """,
        (draft_id, session["user_id"])
    ).fetchone()

    if draft is None:
        conn.close()
        return {
            "success": False,
            "message": "Draft not found."
        }, 404

    caption = request.form.get(
        "caption",
        ""
    ).strip()

    music_name = request.form.get(
        "music_name",
        ""
    ).strip()

    cover_data = request.form.get(
        "cover_data",
        ""
    ).strip()

    music_filename = draft["music_filename"] or ""

    if music_name:
        music_library = get_frameup_music_library()

        if music_name not in music_library:
            conn.close()
            return {
                "success": False,
                "message": "Invalid music selection."
            }, 400

        music_filename = music_library[
            music_name
        ]["filename"]
    else:
        music_filename = ""

    cover_filename = draft["cover_filename"]

    if cover_data.startswith(
        "data:image/jpeg;base64,"
    ):
        import base64

        try:
            cover_bytes = base64.b64decode(
                cover_data.split(",", 1)[1],
                validate=True
            )

            if cover_bytes[:2] == b"\xff\xd8":

                new_cover_filename = (
                    str(uuid.uuid4()) +
                    ".jpg"
                )

                cover_dir = (
                    "static/uploads/reels/covers"
                )

                os.makedirs(
                    cover_dir,
                    exist_ok=True
                )

                with open(
                    os.path.join(
                        cover_dir,
                        new_cover_filename
                    ),
                    "wb"
                ) as cover_file:
                    cover_file.write(cover_bytes)

                if cover_filename:
                    old_cover = os.path.join(
                        cover_dir,
                        cover_filename
                    )

                    if os.path.exists(old_cover):
                        try:
                            os.remove(old_cover)
                        except OSError:
                            pass

                cover_filename = new_cover_filename

        except Exception:
            pass

    conn.execute(
        """
        UPDATE reel_drafts
        SET
            caption = ?,
            cover_filename = ?,
            music_filename = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
          AND user_id = ?
        """,
        (
            caption,
            cover_filename,
            music_filename,
            draft_id,
            session["user_id"]
        )
    )

    conn.commit()
    conn.close()

    return {
        "success": True,
        "message": "Reel draft updated."
    }


def generate_post_video_cover(video_path):
    """
    Generate a JPEG thumbnail from a post video.
    Returns the cover filename, or None if generation fails.
    """
    if not video_path or not os.path.exists(video_path):
        return None

    cover_dir = os.path.join(
        "static",
        "uploads",
        "post_covers"
    )

    os.makedirs(cover_dir, exist_ok=True)

    cover_filename = str(uuid.uuid4()) + ".jpg"
    cover_path = os.path.join(
        cover_dir,
        cover_filename
    )

    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss", "00:00:01",
                "-i", video_path,
                "-frames:v", "1",
                "-q:v", "2",
                cover_path
            ],
            capture_output=True,
            text=True,
            check=True
        )

        if os.path.exists(cover_path) and os.path.getsize(cover_path) > 0:
            return cover_filename

    except (subprocess.CalledProcessError, OSError):
        pass

    try:
        if os.path.exists(cover_path):
            os.remove(cover_path)
    except OSError:
        pass

    return None


def generate_reel_cover(video_path):
    """
    Generate a JPEG cover from a reel video.
    Returns the cover filename, or None if generation fails.
    """
    if not video_path or not os.path.exists(video_path):
        return None

    cover_dir = os.path.join(
        "static",
        "uploads",
        "reels",
        "covers"
    )

    os.makedirs(cover_dir, exist_ok=True)

    cover_filename = str(uuid.uuid4()) + ".jpg"
    cover_path = os.path.join(
        cover_dir,
        cover_filename
    )

    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss", "00:00:01",
                "-i", video_path,
                "-frames:v", "1",
                "-q:v", "2",
                cover_path
            ],
            capture_output=True,
            text=True,
            check=True
        )

        if os.path.exists(cover_path) and os.path.getsize(cover_path) > 0:
            return cover_filename

    except (
        subprocess.CalledProcessError,
        OSError
    ):
        pass

    try:
        if os.path.exists(cover_path):
            os.remove(cover_path)
    except OSError:
        pass

    return None


# FRAMEUP — PUBLISH REEL DRAFT
@app.route("/reels/draft/<int:draft_id>/publish", methods=["POST"])
def publish_reel_draft(draft_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    draft = conn.execute(
        """
        SELECT
            id,
            video_filename,
            caption,
            cover_filename,
            music_filename,
            music_start,
            music_end,
            music_volume
        FROM reel_drafts
        WHERE id = ?
          AND user_id = ?
        """,
        (draft_id, session["user_id"])
    ).fetchone()

    if draft is None:
        conn.close()
        return redirect(url_for("reel_drafts"))

    draft_video = os.path.join(
        "static/uploads/reels/drafts",
        draft["video_filename"]
    )

    if not os.path.exists(draft_video):
        conn.close()
        return redirect(url_for("reel_drafts"))

    os.makedirs(
        "static/uploads/reels",
        exist_ok=True
    )

    music_filename = draft["music_filename"]

    # ---------------------------------------------------------
    # NO MUSIC SELECTED
    # Keep the original video exactly as it was.
    # ---------------------------------------------------------
    if not music_filename:

        published_filename = (
            str(uuid.uuid4()) +
            "." +
            draft["video_filename"].rsplit(".", 1)[-1]
        )

        published_video = os.path.join(
            "static/uploads/reels",
            published_filename
        )

        try:
            os.replace(
                draft_video,
                published_video
            )
        except OSError:
            conn.close()
            return redirect(url_for("reel_drafts"))

    # ---------------------------------------------------------
    # MUSIC SELECTED
    # Replace the video's original audio with FrameUp music.
    # ---------------------------------------------------------
    else:

        music_video_path = os.path.join(
            "static/uploads/story_music",
            music_filename
        )

        if not os.path.exists(music_video_path):
            conn.close()
            return redirect(url_for("reel_drafts"))

        published_filename = (
            str(uuid.uuid4()) +
            ".mp4"
        )

        published_video = os.path.join(
            "static/uploads/reels",
            published_filename
        )

        temp_music = os.path.join(
            "static/uploads/reels",
            "." + str(uuid.uuid4()) + "-music.m4a"
        )

        temp_output = os.path.join(
            "static/uploads/reels",
            "." + str(uuid.uuid4()) + "-video.mp4"
        )

        try:

            # Get the original video's duration.
            duration_result = subprocess.run(
                [
                    "ffprobe",
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    draft_video
                ],
                capture_output=True,
                text=True,
                check=True
            )

            video_duration = float(
                duration_result.stdout.strip()
            )

            # Read selected music timing.
            music_start = (
                float(draft["music_start"])
                if draft["music_start"] is not None
                else 0.0
            )

            music_end = (
                float(draft["music_end"])
                if draft["music_end"] is not None
                else None
            )

            music_start = max(0.0, music_start)

            if music_end is not None:
                music_end = max(
                    music_start,
                    music_end
                )

            # First create the selected music section.
            music_command = [
                "ffmpeg",
                "-y",
                "-ss", str(music_start),
            ]

            if music_end is not None:
                music_command += [
                    "-to", str(music_end)
                ]

            music_command += [
                "-i", music_video_path,
                "-vn",
                "-c:a", "aac",
                "-b:a", "192k",
                temp_music
            ]

            subprocess.run(
                music_command,
                capture_output=True,
                text=True,
                check=True
            )

            # Music volume comes from the reel draft.
            music_volume = (
                float(draft["music_volume"])
                if draft["music_volume"] is not None
                else 1.0
            )

            music_volume = max(
                0.0,
                min(1.0, music_volume)
            )

            # Use the selected music repeatedly if the Reel is
            # longer than the selected music section.
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i", draft_video,
                    "-stream_loop", "-1",
                    "-i", temp_music,
                    "-filter_complex",
                    f"[1:a]volume={music_volume}[music]",
                    "-map", "0:v:0",
                    "-map", "[music]",
                    "-t", str(video_duration),
                    "-c:v", "libx264",
                    "-preset", "medium",
                    "-crf", "23",
                    "-pix_fmt", "yuv420p",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-movflags", "+faststart",
                    temp_output
                ],
                capture_output=True,
                text=True,
                check=True
            )

            os.replace(
                temp_output,
                published_video
            )

        except (
            subprocess.CalledProcessError,
            ValueError,
            OSError
        ):
            for temporary_file in (
                temp_music,
                temp_output
            ):
                try:
                    if os.path.exists(temporary_file):
                        os.remove(temporary_file)
                except OSError:
                    pass

            conn.close()
            return redirect(url_for("reel_drafts"))

        finally:
            try:
                if os.path.exists(temp_music):
                    os.remove(temp_music)
            except OSError:
                pass

            try:
                if os.path.exists(temp_output):
                    os.remove(temp_output)
            except OSError:
                pass

    # Generate a cover automatically when no cover was selected.
    cover_filename = draft["cover_filename"]

    if not cover_filename:
        cover_filename = generate_reel_cover(
            os.path.join(
                "static",
                "uploads",
                "reels",
                published_filename
            )
        )

    conn.execute(
        """
        INSERT INTO reels
        (
            user_id,
            video_filename,
            caption,
            cover_filename,
            music_filename,
            music_start,
            music_end
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session["user_id"],
            published_filename,
            draft["caption"],
            cover_filename,
            draft["music_filename"],
            draft["music_start"],
            draft["music_end"]
        )
    )

    conn.execute(
        """
        DELETE FROM reel_drafts
        WHERE id = ?
          AND user_id = ?
        """,
        (draft_id, session["user_id"])
    )

    conn.commit()
    conn.close()

    return redirect(url_for("reels"))

@app.route("/reels/draft/<int:draft_id>/delete", methods=["POST"])
def delete_reel_draft(draft_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    draft = conn.execute(
        """
        SELECT
            video_filename,
            cover_filename
        FROM reel_drafts
        WHERE id = ?
          AND user_id = ?
        """,
        (draft_id, session["user_id"])
    ).fetchone()

    if draft is None:
        conn.close()
        return redirect(url_for("reel_drafts"))

    video_path = os.path.join(
        "static/uploads/reels/drafts",
        draft["video_filename"]
    )

    if os.path.exists(video_path):
        try:
            os.remove(video_path)
        except OSError:
            pass

    if draft["cover_filename"]:
        cover_path = os.path.join(
            "static/uploads/reels/covers",
            draft["cover_filename"]
        )

        if os.path.exists(cover_path):
            try:
                os.remove(cover_path)
            except OSError:
                pass

    conn.execute(
        """
        DELETE FROM reel_drafts
        WHERE id = ?
          AND user_id = ?
        """,
        (draft_id, session["user_id"])
    )

    conn.commit()
    conn.close()

    return redirect(url_for("reel_drafts"))


@app.route("/reels", methods=["GET", "POST"])
def reels():

    if "user_id" not in session:
        return redirect(url_for("login"))

    requested_reel = request.args.get("reel", "").strip()

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    if request.method == "POST":

        video = request.files.get("video")
        caption = request.form.get("caption", "").strip()
        cover_data = request.form.get("cover_data", "").strip()
        music_name = request.form.get("music_name", "").strip()

        music_filename = ""

        if music_name:
            music_library = get_frameup_music_library()

            if music_name not in music_library:
                conn.close()
                return "Invalid music selection.", 400

            music_filename = music_library[music_name]["filename"]

        if not video or not video.filename:
            conn.close()
            return "Please choose a video."

        allowed = {
            "mp4",
            "webm",
            "mov",
            "m4v"
        }

        extension = video.filename.rsplit(".", 1)[-1].lower()

        if extension not in allowed:
            conn.close()
            return "Unsupported video format."

        filename = str(uuid.uuid4()) + "." + extension

        os.makedirs("static/uploads/reels", exist_ok=True)

        video.save(
            os.path.join(
                "static/uploads/reels",
                filename
            )
        )

        cover_filename = None

        if cover_data.startswith("data:image/jpeg;base64,"):

            import base64

            try:
                cover_bytes = base64.b64decode(
                    cover_data.split(",", 1)[1],
                    validate=True
                )

                if cover_bytes[:2] == b"\xff\xd8":

                    cover_filename = (
                        str(uuid.uuid4()) + ".jpg"
                    )

                    cover_dir = (
                        "static/uploads/reels/covers"
                    )

                    os.makedirs(
                        cover_dir,
                        exist_ok=True
                    )

                    with open(
                        os.path.join(
                            cover_dir,
                            cover_filename
                        ),
                        "wb"
                    ) as cover_file:
                        cover_file.write(cover_bytes)

            except Exception:
                cover_filename = None

        conn.execute(
            """
            INSERT INTO reels
            (
                user_id,
                video_filename,
                caption,
                cover_filename,
                music_filename
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                filename,
                caption,
                cover_filename,
                music_filename
            )
        )

        conn.commit()

    reels_list = conn.execute(
        """
        SELECT
            reels.id,
            reels.video_filename,
            reels.caption,
            reels.cover_filename,
            reels.music_filename,
            reels.music_start,
            reels.music_end,
            reels.created_at,
            users.id AS user_id,
            users.username,
            users.profile_picture,
            users.is_verified,
            users.is_blue_verified,

            EXISTS (
                SELECT 1
                FROM follows
                WHERE follows.follower_id = ?
                AND follows.following_id = reels.user_id
            ) AS is_following,

            EXISTS (
                SELECT 1
                FROM follow_requests
                WHERE follow_requests.requester_id = ?
                AND follow_requests.target_id = reels.user_id
            ) AS has_pending_request,

            (
                SELECT COUNT(*)
                FROM reel_likes
                WHERE reel_likes.reel_id = reels.id
            ) AS like_count,

            (
                SELECT COUNT(*)
                FROM reel_comments
                WHERE reel_comments.reel_id = reels.id
            ) AS comment_count,

            (
                SELECT COUNT(*)
                FROM reel_views
                WHERE reel_views.reel_id = reels.id
            ) AS view_count,


            EXISTS (
                SELECT 1
                FROM reel_likes
                WHERE reel_likes.reel_id = reels.id
                AND reel_likes.user_id = ?
            ) AS user_liked,

            EXISTS (
                SELECT 1
                FROM saved_reels
                WHERE saved_reels.reel_id = reels.id
                AND saved_reels.user_id = ?
            ) AS user_saved

        FROM reels
        JOIN users
        ON reels.user_id = users.id

        WHERE NOT EXISTS (
            SELECT 1
            FROM reel_not_interested
            WHERE reel_not_interested.reel_id = reels.id
            AND reel_not_interested.user_id = ?
        )

        ORDER BY reels.id DESC
        """,
        (
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"],
            session["user_id"]
        )
    ).fetchall()

    conn.close()

    music_library = get_frameup_music_library()

    return render_template(
        "reels.html",
        reels=reels_list,
        requested_reel=requested_reel,
        music_library=music_library
    )




@app.route("/api/story/<int:story_id>/reply", methods=["POST"])
def story_reply(story_id):

    if "user_id" not in session:
        return {"success": False, "error": "Not logged in"}, 401

    data = request.get_json(silent=True) or {}
    content = str(data.get("content", "")).strip()

    if not content:
        return {"success": False, "error": "Message is empty"}, 400

    if len(content) > 500:
        return {"success": False, "error": "Message is too long"}, 400

    conn = get_db()

    story = conn.execute(
        """
        SELECT id, user_id
        FROM stories
        WHERE id = ?
        """,
        (story_id,)
    ).fetchone()

    if story is None:
        conn.close()
        return {"success": False, "error": "Story not found"}, 404

    sender_id = session["user_id"]
    story_owner_id = story["user_id"]

    # Save the story reply.
    conn.execute(
        """
        INSERT INTO story_replies
        (story_id, sender_id, content)
        VALUES (?, ?, ?)
        """,
        (story_id, sender_id, content)
    )

    # Also create a normal DM so it appears in the owner's inbox.
    if sender_id != story_owner_id:
        conn.execute(
            """
            INSERT INTO messages
            (sender_id, receiver_id, content, is_read)
            VALUES (?, ?, ?, 0)
            """,
            (
                sender_id,
                story_owner_id,
                content
            )
        )

    conn.commit()
    conn.close()

    return {
        "success": True
    }


@app.route("/api/story/<int:story_id>/reaction", methods=["POST"])
def story_reaction(story_id):

    if "user_id" not in session:
        return {"success": False, "error": "Not logged in"}, 401

    data = request.get_json(silent=True) or {}
    reaction = data.get("reaction", "❤️")

    conn = get_db()

    story = conn.execute(
        "SELECT id FROM stories WHERE id = ?",
        (story_id,)
    ).fetchone()

    if story is None:
        conn.close()
        return {"success": False, "error": "Story not found"}, 404

    existing = conn.execute(
        """
        SELECT id, reaction
        FROM story_reactions
        WHERE story_id = ? AND user_id = ?
        """,
        (story_id, session["user_id"])
    ).fetchone()

    if existing:
        if existing["reaction"] == reaction:
            conn.execute(
                """
                DELETE FROM story_reactions
                WHERE story_id = ? AND user_id = ?
                """,
                (story_id, session["user_id"])
            )
            liked = False
        else:
            conn.execute(
                """
                UPDATE story_reactions
                SET reaction = ?, created_at = CURRENT_TIMESTAMP
                WHERE story_id = ? AND user_id = ?
                """,
                (reaction, story_id, session["user_id"])
            )
            liked = True
    else:
        conn.execute(
            """
            INSERT INTO story_reactions
            (story_id, user_id, reaction)
            VALUES (?, ?, ?)
            """,
            (story_id, session["user_id"], reaction)
        )
        liked = True

    conn.commit()
    conn.close()

    return {
        "success": True,
        "liked": liked,
        "reaction": reaction
    }


@app.route("/story/<int:story_id>")
def view_story(story_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    story = conn.execute(
        """
        SELECT
            stories.id,
            stories.user_id,
            stories.media_filename,
            stories.media_type,
            stories.caption,
            stories.created_at,
            stories.expires_at,
            stories.music_name,
            stories.music_filename,

            story_users.username,
            story_users.profile_picture,
            story_users.is_blue_verified,
            story_users.is_verified,

            stories.source_post_id,
            source_posts.user_id AS source_post_user_id,
            source_users.username AS source_username,
            source_users.profile_picture AS source_profile_picture

        FROM stories

        JOIN users AS story_users
        ON stories.user_id = story_users.id

        LEFT JOIN posts AS source_posts
        ON stories.source_post_id = source_posts.id

        LEFT JOIN users AS source_users
        ON source_posts.user_id = source_users.id

        WHERE stories.id = ?
        """,
        (story_id,)
    ).fetchone()

    if story is None:
        conn.close()
        return "Story not found or expired."
        # Record that the current user viewed this story
    if session["user_id"] != story["user_id"]:
        conn.execute("""
            INSERT OR IGNORE INTO story_views (story_id, viewer_id)
            VALUES (?, ?)
        """, (story["id"], session["user_id"]))
        conn.commit()

    # All active stories belonging ONLY to this user
    stories = conn.execute(
        """
        SELECT
            stories.id,
            stories.media_filename,
            stories.media_type,
            stories.caption,
            stories.created_at,
            stories.music_name,
            stories.music_filename,

            story_users.username,
            story_users.profile_picture,
            story_users.is_blue_verified,
            story_users.is_verified,

            stories.source_post_id,
            source_posts.user_id AS source_post_user_id,
            source_users.username AS source_username,
            source_users.profile_picture AS source_profile_picture

        FROM stories

        JOIN users AS story_users
        ON stories.user_id = story_users.id

        LEFT JOIN posts AS source_posts
        ON stories.source_post_id = source_posts.id

        LEFT JOIN users AS source_users
        ON source_posts.user_id = source_users.id

        WHERE stories.expires_at > datetime('now', 'localtime')

        ORDER BY (SELECT MAX(s2.id) FROM stories s2 WHERE s2.user_id = stories.user_id AND s2.expires_at > datetime('now', 'localtime')) DESC,
                 stories.user_id,
                 stories.id ASC
        """,
    ).fetchall()

    conn.close()

    return render_template(
        "story_view.html",
        story=story,
        stories=stories
    )

def highlight_time_ago(created_at):
    from datetime import datetime, timezone

    if not created_at:
        return ""

    try:
        created = datetime.fromisoformat(
            str(created_at).replace("Z", "+00:00")
        )

        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)

        now = datetime.now(timezone.utc)

        seconds = max(
            0,
            int((now - created).total_seconds())
        )

        if seconds < 60:
            return f"{seconds}s"

        minutes = seconds // 60

        if minutes < 60:
            return f"{minutes}m"

        hours = minutes // 60

        if hours < 24:
            return f"{hours}h"

        days = hours // 24

        if days < 7:
            return f"{days}d"

        weeks = days // 7

        if weeks < 5:
            return f"{weeks}w"

        months = days // 30

        if months < 12:
            return f"{months}mo"

        years = days // 365

        return f"{years}y"

    except Exception:
        return ""
@app.route("/highlight/<int:highlight_id>")
def view_highlight(highlight_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    highlight = conn.execute(
        """
        SELECT
            highlights.id,
            highlights.title,
            highlights.user_id,
            highlights.created_at,
            users.username
        FROM highlights
        JOIN users
        ON highlights.user_id = users.id
        WHERE highlights.id = ?
        """,
        (highlight_id,)
    ).fetchone()

    if highlight is None:
        conn.close()
        return "Highlight not found."

    stories = conn.execute(
        """
        SELECT
            stories.id,
            stories.media_filename,
            stories.media_type,
            stories.caption,
            stories.created_at,
            stories.music_name,
            stories.music_filename
        FROM highlight_stories
        JOIN stories
        ON highlight_stories.story_id = stories.id
        WHERE highlight_stories.highlight_id = ?
        ORDER BY highlight_stories.id ASC
        """,
        (highlight_id,)
    ).fetchall()

    other_highlights = [
        dict(row)
        for row in conn.execute(
            """
            SELECT
                highlights.id,
                highlights.title,
                highlights.created_at,
                (
                    SELECT stories.media_filename
                    FROM highlight_stories
                    JOIN stories
                    ON highlight_stories.story_id = stories.id
                    WHERE highlight_stories.highlight_id = highlights.id
                    ORDER BY highlight_stories.id ASC
                    LIMIT 1
                ) AS preview_media,
                (
                    SELECT stories.media_type
                    FROM highlight_stories
                    JOIN stories
                    ON highlight_stories.story_id = stories.id
                    WHERE highlight_stories.highlight_id = highlights.id
                    ORDER BY highlight_stories.id ASC
                    LIMIT 1
                ) AS preview_media_type
            FROM highlights
            WHERE highlights.user_id = ?
            ORDER BY highlights.id ASC
            """,
            (highlight["user_id"],)
        ).fetchall()
    ]

    conn.close()

    return render_template(
        "highlight_view.html",
        highlight=highlight,
        stories=stories,
        other_highlights=other_highlights,
        highlight_time_ago=highlight_time_ago(
             highlight["created_at"]
    )
)

@app.route("/highlights")
def highlights():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        """
        SELECT id, username
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    if user is None:
        conn.close()
        return redirect(url_for("login"))

    # Story Archive:
    # Include expired stories because they remain available
    # for creating Highlights.
    user_stories = conn.execute(
        """
        SELECT
            id,
            media_filename,
            media_type,
            caption,
            created_at
        FROM stories
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (session["user_id"],)
    ).fetchall()

    conn.close()

    return render_template(
        "highlights.html",
        stories=user_stories,
        username=user["username"]
    )

@app.route("/highlights/create", methods=["GET", "POST"])
def create_highlight():

    if "user_id" not in session:
        return redirect(url_for("login"))

    story_ids = request.args.getlist("story_ids")

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        selected_story_ids = request.form.getlist("story_ids")

        if not title:
            return "Please enter a Highlight name."

        if not selected_story_ids:
            return "Please select at least one Story."

        conn = get_db()

        # Make sure the selected Stories belong to the logged-in user.
        placeholders = ",".join("?" for _ in selected_story_ids)

        valid_stories = conn.execute(
            f"""
            SELECT id
            FROM stories
            WHERE user_id = ?
            AND id IN ({placeholders})
            """,
            [session["user_id"], *selected_story_ids]
        ).fetchall()

        valid_ids = [str(row["id"]) for row in valid_stories]

        if not valid_ids:
            conn.close()
            return "No valid Stories were selected."

        cursor = conn.execute(
            """
            INSERT INTO highlights (user_id, title)
            VALUES (?, ?)
            """,
            (session["user_id"], title)
        )

        highlight_id = cursor.lastrowid

        for story_id in selected_story_ids:
            if story_id in valid_ids:
                conn.execute(
                    """
                    INSERT INTO highlight_stories
                    (highlight_id, story_id)
                    VALUES (?, ?)
                    """,
                    (highlight_id, story_id)
                )

        conn.commit()
        conn.close()

        return redirect(
            url_for(
                "profile",
                username=session.get("username")
            )
        )

    conn = get_db()

    placeholders = ",".join("?" for _ in story_ids)

    stories = []

    if story_ids:
        stories = conn.execute(
            f"""
            SELECT
                id,
                media_filename,
                media_type,
                created_at
            FROM stories
            WHERE user_id = ?
            AND id IN ({placeholders})
            ORDER BY created_at ASC, id ASC
            """,
            [session["user_id"], *story_ids]
        ).fetchall()

    conn.close()

    return render_template(
        "highlight_create.html",
        stories=stories,
        story_ids=story_ids
    )


@app.route("/notifications")
def notifications():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    notifications = conn.execute(
    """
    SELECT
        notifications.id,
        notifications.type,
        notifications.message,
        notifications.post_id,
        notifications.reel_id,
        notifications.is_read,
        notifications.created_at,
        notifications.sender_id,
        users.username AS sender_username,
        users.profile_picture AS sender_profile_picture,

        EXISTS(
            SELECT 1
            FROM follows
            WHERE follows.follower_id = ?
            AND follows.following_id = notifications.sender_id
        ) AS is_following

    FROM notifications

    LEFT JOIN users
    ON notifications.sender_id = users.id

    WHERE notifications.user_id = ?

    ORDER BY notifications.id DESC
    """,
    (
        session["user_id"],
        session["user_id"]
    )
).fetchall()


    conn.commit()
    conn.close()

    return render_template(
        "notifications.html",
        notifications=notifications
    )

@app.route("/notifications/<int:notification_id>/read", methods=["POST"])
def mark_notification_read(notification_id):

    if "user_id" not in session:
        return {"success": False}, 401

    conn = get_db()

    conn.execute(
        """
        UPDATE notifications
        SET is_read = 1
        WHERE id = ?
          AND user_id = ?
        """,
        (notification_id, session["user_id"])
    )

    conn.commit()
    conn.close()

    return {"success": True}


@app.route("/notifications/panel")
def notifications_panel():

    if "user_id" not in session:
        return "", 401

    conn = get_db()

    notifications = conn.execute(
        """
        SELECT
            notifications.id,
            notifications.type,
            notifications.message,
            notifications.post_id,
            notifications.reel_id,
            notifications.is_read,
            notifications.created_at,
            notifications.sender_id,
            users.username AS sender_username,
            users.profile_picture AS sender_profile_picture,

            EXISTS(
                SELECT 1
                FROM follows
                WHERE follows.follower_id = ?
                AND follows.following_id = notifications.sender_id
            ) AS is_following

        FROM notifications

        LEFT JOIN users
        ON notifications.sender_id = users.id

        WHERE notifications.user_id = ?

        ORDER BY notifications.id DESC
        """,
        (
            session["user_id"],
            session["user_id"]
        )
    ).fetchall()

    conn.close()

    return render_template(
        "notifications_panel.html",
        notifications=notifications
    )

@app.route("/blocked")
def blocked():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    blocked_users = conn.execute("""
        SELECT users.id, users.username
        FROM blocked_users
        JOIN users ON blocked_users.blocked_id = users.id
        WHERE blocked_users.blocker_id = ?
        ORDER BY blocked_users.id DESC
    """, (session["user_id"],)).fetchall()

    conn.close()

    return render_template(
        "blocked.html",
        blocked_users=blocked_users
    )


@app.route("/block/<int:user_id>", methods=["POST"])
def block_user(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if user_id == session["user_id"]:
        return redirect(url_for("home"))

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    conn.execute("""
        INSERT OR IGNORE INTO blocked_users
        (blocker_id, blocked_id)
        VALUES (?, ?)
    """, (
        session["user_id"],
        user_id
    ))

    conn.commit()
    conn.close()

    return redirect(request.referrer or url_for("home"))


@app.route("/unblock/<int:user_id>", methods=["POST"])
def unblock_user(user_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    conn.execute("""
        DELETE FROM blocked_users
        WHERE blocker_id = ?
        AND blocked_id = ?
    """, (
        session["user_id"],
        user_id
    ))

    conn.commit()
    conn.close()

    return redirect(url_for("blocked"))


@app.route("/ad-preferences")
def ad_preferences():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    conn.close()

    return render_template(
        "ad_preferences.html",
        user=user
    )


@app.route("/manage-accounts")
def manage_accounts():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    conn.close()

    return render_template(
        "manage_accounts.html",
        user=user
    )


@app.route("/your-information")
def your_information():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    conn.close()

    return render_template(
        "your_information.html",
        user=user
    )


@app.route("/connected-experiences")
def connected_experiences():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    conn.close()

    return render_template(
        "connected_experiences.html",
        user=user
    )


@app.route("/change-password", methods=["GET", "POST"])
def change_password():

    if "user_id" not in session:
        return redirect(url_for("login"))

    error = None
    success = None

    if request.method == "POST":

        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        conn = get_db()

        user = conn.execute(
            """
            SELECT id, email, password
            FROM users
            WHERE id = ?
            """,
            (session["user_id"],)
        ).fetchone()

        if not user:
            conn.close()
            return redirect(url_for("logout"))

        if not check_password_hash(user["password"], current_password):
            error = "Your current password is incorrect."

        elif len(new_password) < 8:
            error = "Your new password must be at least 8 characters."

        elif new_password != confirm_password:
            error = "The new passwords do not match."

        elif check_password_hash(user["password"], new_password):
            error = "Your new password must be different from your current password."

        else:
            from datetime import datetime, timedelta

            verification_code = str(uuid.uuid4().int)[-6:]

            verification_expires = (
                datetime.now() + timedelta(minutes=10)
            ).isoformat()

            try:
                conn.execute(
                    """
                    UPDATE users
                    SET password_change_code = ?,
                        password_change_expires = ?
                    WHERE id = ?
                    """,
                    (
                        verification_code,
                        verification_expires,
                        user["id"]
                    )
                )

                conn.commit()

                message = Message(
                    subject="Your FrameUp password change code",
                    sender=app.config["MAIL_DEFAULT_SENDER"],
                    recipients=[user["email"]]
                )

                message.body = f"""FrameUp password change

Your verification code is:

{verification_code}

This code expires in 10 minutes.

Enter this code on FrameUp to confirm your password change.

If you did not request a password change, you can ignore this email.

— FrameUp Security
"""

                mail.send(message)

                session["password_change_user_id"] = user["id"]
                session["password_change_new_password"] = new_password

                conn.close()

                return redirect(url_for("verify_password_change"))

            except Exception as e:

                print("PASSWORD CHANGE EMAIL ERROR:", e)

                conn.rollback()
                conn.close()

                error = "We couldn't send the verification email. Please try again."

        conn.close()

    return render_template(
        "change_password.html",
        error=error,
        success=success
    )


@app.route("/verify-password-change", methods=["GET", "POST"])
def verify_password_change():

    user_id = session.get("password_change_user_id")
    new_password = session.get("password_change_new_password")

    if not user_id or not new_password:
        return redirect(url_for("change_password"))

    conn = get_db()

    user = conn.execute(
        """
        SELECT id, username, password_change_code,
               password_change_expires
        FROM users
        WHERE id = ?
        """,
        (user_id,)
    ).fetchone()

    if not user:
        conn.close()
        session.pop("password_change_user_id", None)
        session.pop("password_change_new_password", None)
        return redirect(url_for("change_password"))

    error = None

    if request.method == "POST":

        code = request.form.get("code", "").strip()

        if not user["password_change_code"]:
            error = "Your verification code is missing. Please request a new one."

        elif not user["password_change_expires"]:
            error = "Your verification code has expired. Please request a new one."

        else:
            from datetime import datetime

            try:
                expires = datetime.fromisoformat(
                    user["password_change_expires"]
                )
            except ValueError:
                expires = None

            if not expires:
                error = "Your verification code is invalid. Please request a new one."

            elif datetime.now() > expires:
                error = "Your verification code has expired. Please request a new one."

            elif code != user["password_change_code"]:
                error = "Incorrect verification code."

            else:
                password_hash = generate_password_hash(new_password)

                conn.execute(
                    """
                    UPDATE users
                    SET password = ?,
                        password_change_code = '',
                        password_change_expires = ''
                    WHERE id = ?
                    """,
                    (
                        password_hash,
                        user["id"]
                    )
                )

                conn.commit()
                conn.close()

                session.pop("password_change_user_id", None)
                session.pop("password_change_new_password", None)

                return redirect(url_for("password_change_success"))

    conn.close()

    return render_template(
        "verify_password_change.html",
        error=error
    )


@app.route("/password-change-success")
def password_change_success():

    if "user_id" not in session:
        return redirect(url_for("login"))

    return render_template("password_change_success.html")



@app.route("/update-profile-field", methods=["POST"])
def update_profile_field():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "You must be logged in."
        }), 401

    field = request.form.get("field", "").strip()
    value = request.form.get("value", "")

    allowed_fields = {
        "name",
        "username",
        "email",
        "bio",
        "website",
        "gender",
        "show_account_suggestions"
    }

    if field not in allowed_fields:
        return jsonify({
            "success": False,
            "error": "Invalid profile field."
        }), 400

    if field in {"username", "email"}:
        value = value.strip()

        if not value:
            return jsonify({
                "success": False,
                "error": (
                    "Username and email cannot be empty."
                )
            }), 400

    if field == "email":
        value = value.lower()

    if field == "show_account_suggestions":
        value = 1 if str(value).lower() in {
            "1", "true", "on", "yes"
        } else 0

    conn = get_db()

    if field in {"username", "email"}:

        existing = conn.execute(
            f"""
            SELECT id
            FROM users
            WHERE id != ?
            AND LOWER({field}) = LOWER(?)
            LIMIT 1
            """,
            (
                session["user_id"],
                value
            )
        ).fetchone()

        if existing:
            conn.close()

            return jsonify({
                "success": False,
                "error": (
                    "That username or email is already being used."
                )
            }), 409

    conn.execute(
        f"""
        UPDATE users
        SET {field} = ?
        WHERE id = ?
        """,
        (
            value,
            session["user_id"]
        )
    )

    conn.commit()

    if field == "username":
        session["username"] = value

    conn.close()

    return jsonify({
        "success": True,
        "field": field,
        "value": value
    })



@app.route("/account-type", methods=["GET", "POST"])
def account_type():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    if request.method == "POST":
        account_type_value = request.form.get(
            "account_type",
            "personal"
        ).strip().lower()

        allowed_types = {
            "personal",
            "creator",
            "business"
        }

        if account_type_value not in allowed_types:
            conn.close()
            return jsonify({
                "success": False,
                "error": "Invalid account type."
            }), 400

        conn.execute(
            """
            UPDATE users
            SET account_type = ?
            WHERE id = ?
            """,
            (
                account_type_value,
                session["user_id"]
            )
        )

        conn.commit()
        conn.close()

        return jsonify({
            "success": True,
            "account_type": account_type_value
        })

    user = conn.execute(
        """
        SELECT account_type
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    conn.close()

    return render_template(
        "account_type.html",
        user=user
    )



@app.route("/professional-insights")
def professional_insights():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]

    conn = get_db()

    stats = conn.execute(
        """
        SELECT
            (SELECT COUNT(*)
             FROM posts
             WHERE user_id = ? AND is_archived = 0) AS posts,

            (SELECT COUNT(*)
             FROM likes l
             JOIN posts p ON p.id = l.post_id
             WHERE p.user_id = ? AND p.is_archived = 0) AS post_likes,

            (SELECT COUNT(*)
             FROM comments c
             JOIN posts p ON p.id = c.post_id
             WHERE p.user_id = ? AND p.is_archived = 0) AS post_comments,

            (SELECT COUNT(*)
             FROM reels
             WHERE user_id = ?) AS reels,

            (SELECT COUNT(*)
             FROM reel_likes rl
             JOIN reels r ON r.id = rl.reel_id
             WHERE r.user_id = ?) AS reel_likes,

            (SELECT COUNT(*)
             FROM reel_comments rc
             JOIN reels r ON r.id = rc.reel_id
             WHERE r.user_id = ?) AS reel_comments,

            (SELECT COUNT(*)
             FROM reel_views rv
             JOIN reels r ON r.id = rv.reel_id
             WHERE r.user_id = ?) AS reel_views,

            (SELECT COUNT(*)
             FROM follows
             WHERE following_id = ?) AS followers,

            (SELECT COUNT(*)
             FROM follows
             WHERE follower_id = ?) AS following
        """,
        (
            user_id,
            user_id,
            user_id,
            user_id,
            user_id,
            user_id,
            user_id,
            user_id,
            user_id
        )
    ).fetchone()

    recent_posts = conn.execute(
        """
        SELECT
            p.id,
            p.content,
            p.media_type,
            p.created_at,
            COUNT(DISTINCT l.id) AS likes,
            COUNT(DISTINCT c.id) AS comments
        FROM posts p
        LEFT JOIN likes l
            ON l.post_id = p.id
        LEFT JOIN comments c
            ON c.post_id = p.id
        WHERE p.user_id = ?
          AND p.is_archived = 0
        GROUP BY p.id
        ORDER BY p.created_at DESC
        LIMIT 10
        """,
        (user_id,)
    ).fetchall()

    recent_reels = conn.execute(
        """
        SELECT
            r.id,
            r.caption,
            r.created_at,
            COUNT(DISTINCT rv.id) AS views,
            COUNT(DISTINCT rl.id) AS likes,
            COUNT(DISTINCT rc.id) AS comments
        FROM reels r
        LEFT JOIN reel_views rv
            ON rv.reel_id = r.id
        LEFT JOIN reel_likes rl
            ON rl.reel_id = r.id
        LEFT JOIN reel_comments rc
            ON rc.reel_id = r.id
        WHERE r.user_id = ?
        GROUP BY r.id
        ORDER BY r.created_at DESC
        LIMIT 10
        """,
        (user_id,)
    ).fetchall()

    conn.close()

    return render_template(
        "professional_insights.html",
        stats=stats,
        recent_posts=recent_posts,
        recent_reels=recent_reels
    )


@app.route("/professional-promotions", methods=["GET", "POST"])
def professional_promotions():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    conn = get_db()

    if request.method == "POST":
        post_id = request.form.get("post_id", "").strip()
        goal = request.form.get("goal", "profile_visits").strip().lower()

        try:
            budget_per_day = float(
                request.form.get("budget_per_day", "1")
            )
            duration_days = int(
                request.form.get("duration_days", "1")
            )
        except (TypeError, ValueError):
            conn.close()
            return jsonify({
                "success": False,
                "error": "Invalid budget or duration."
            }), 400

        allowed_goals = {
            "profile_visits",
            "website_visits",
            "engagement"
        }

        if goal not in allowed_goals:
            conn.close()
            return jsonify({
                "success": False,
                "error": "Invalid promotion goal."
            }), 400

        if not post_id.isdigit():
            conn.close()
            return jsonify({
                "success": False,
                "error": "Please select a post."
            }), 400

        if budget_per_day < 1000:
            conn.close()
            return jsonify({
                "success": False,
                "error": "Daily budget must be at least 1,000 RWF."
            }), 400

        if duration_days < 1 or duration_days > 30:
            conn.close()
            return jsonify({
                "success": False,
                "error": "Duration must be between 1 and 30 days."
            }), 400

        post = conn.execute(
            """
            SELECT id
            FROM posts
            WHERE id = ?
              AND user_id = ?
              AND is_archived = 0
            """,
            (int(post_id), user_id)
        ).fetchone()

        if not post:
            conn.close()
            return jsonify({
                "success": False,
                "error": "That post is not available."
            }), 404

        total_budget = round(
            budget_per_day * duration_days,
            2
        )

        conn.execute(
            """
            INSERT INTO promotions
            (
                user_id,
                post_id,
                goal,
                budget_per_day,
                duration_days,
                total_budget,
                spent_amount,
                impressions,
                clicks,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, 0.0, 0, 0, 'draft')
            """,
            (
                user_id,
                int(post_id),
                goal,
                budget_per_day,
                duration_days,
                total_budget
            )
        )

        promotion_id = conn.execute(
            "SELECT last_insert_rowid()"
        ).fetchone()[0]

        conn.execute(
            """
            INSERT INTO promotion_payments
            (
                promotion_id,
                user_id,
                amount_rwf,
                currency,
                provider,
                status
            )
            VALUES (?, ?, ?, 'RWF', 'sandbox', 'pending')
            """,
            (
                promotion_id,
                user_id,
                int(round(total_budget))
            )
        )

        conn.commit()
        conn.close()

        return jsonify({
            "success": True,
            "promotion_id": promotion_id,
            "amount_rwf": int(round(total_budget)),
            "payment_status": "pending"
        })

    posts = conn.execute(
        """
        SELECT
            id,
            content,
            media_type,
            image_filename,
            created_at
        FROM posts
        WHERE user_id = ?
          AND is_archived = 0
        ORDER BY created_at DESC
        """,
        (user_id,)
    ).fetchall()

    promotions = conn.execute(
        """
        SELECT
            pr.id,
            pr.post_id,
            pr.goal,
            pr.budget_per_day,
            pr.duration_days,
            pr.status,
            pr.created_at,
            p.content,
            p.media_type,
            (
                SELECT pp.status
                FROM promotion_payments pp
                WHERE pp.promotion_id = pr.id
                  AND pp.user_id = pr.user_id
                ORDER BY pp.id DESC
                LIMIT 1
            ) AS payment_status
        FROM promotions pr
        JOIN posts p
            ON p.id = pr.post_id
        WHERE pr.user_id = ?
        ORDER BY pr.created_at DESC
        """,
        (user_id,)
    ).fetchall()

    conn.close()

    return render_template(
        "professional_promotions.html",
        posts=posts,
        promotions=promotions
    )


@app.post("/professional-promotions/<int:promotion_id>/pay")
def pay_professional_promotion(promotion_id):
    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "Login required."
        }), 401

    conn = get_db()

    payment = conn.execute(
        """
        SELECT
            pp.id,
            pp.promotion_id,
            pp.user_id,
            pp.amount_rwf,
            pp.status
        FROM promotion_payments pp
        WHERE pp.promotion_id = ?
          AND pp.user_id = ?
        ORDER BY pp.id DESC
        LIMIT 1
        """,
        (
            promotion_id,
            session["user_id"]
        )
    ).fetchone()

    if not payment:
        conn.close()

        return jsonify({
            "success": False,
            "error": "Payment record not found."
        }), 404

    if payment["status"] == "paid":
        conn.close()

        return jsonify({
            "success": True,
            "already_paid": True
        })

    if payment["status"] != "pending":
        conn.close()

        return jsonify({
            "success": False,
            "error": "This payment is no longer pending."
        }), 400

    from datetime import datetime

    provider_reference = (
        f"FRAMEUP-SANDBOX-{payment['id']}"
    )

    conn.execute(
        """
        UPDATE promotion_payments
        SET status = 'paid',
            provider = 'sandbox',
            provider_reference = ?,
            paid_at = ?
        WHERE id = ?
        """,
        (
            provider_reference,
            datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
            payment["id"]
        )
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "payment_id": payment["id"],
        "amount_rwf": payment["amount_rwf"],
        "provider_reference": provider_reference
    })


@app.post("/professional-promotions/<int:promotion_id>/start")
def start_professional_promotion(promotion_id):
    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "You must be logged in."
        }), 401

    conn = get_db()

    promotion = conn.execute(
        """
        SELECT
            id,
            status,
            duration_days,
            total_budget,
            spent_amount
        FROM promotions
        WHERE id = ?
          AND user_id = ?
        """,
        (promotion_id, session["user_id"])
    ).fetchone()

    if not promotion:
        conn.close()
        return jsonify({
            "success": False,
            "error": "Promotion not found."
        }), 404

    if promotion["status"] == "active":
        conn.close()
        return jsonify({
            "success": False,
            "error": "Promotion is already active."
        }), 400

    if promotion["spent_amount"] >= promotion["total_budget"]:
        conn.close()
        return jsonify({
            "success": False,
            "error": "This promotion has used its entire budget."
        }), 400

    payment = conn.execute(
        """
        SELECT status
        FROM promotion_payments
        WHERE promotion_id = ?
          AND user_id = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (
            promotion_id,
            session["user_id"]
        )
    ).fetchone()

    if not payment or payment["status"] != "paid":
        conn.close()
        return jsonify({
            "success": False,
            "error": "Payment is required before starting this promotion."
        }), 400

    payment = conn.execute(
        """
        SELECT status
        FROM promotion_payments
        WHERE promotion_id = ?
          AND user_id = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (
            promotion_id,
            session["user_id"]
        )
    ).fetchone()

    if not payment or payment["status"] != "paid":
        conn.close()
        return jsonify({
            "success": False,
            "error": "Payment is required before starting this promotion."
        }), 400

    from datetime import datetime, timedelta

    started_at = datetime.utcnow()
    ended_at = started_at + timedelta(
        days=promotion["duration_days"]
    )

    conn.execute(
        """
        UPDATE promotions
        SET status = 'active',
            started_at = ?,
            ended_at = ?
        WHERE id = ?
          AND user_id = ?
        """,
        (
            started_at.strftime("%Y-%m-%d %H:%M:%S"),
            ended_at.strftime("%Y-%m-%d %H:%M:%S"),
            promotion_id,
            session["user_id"]
        )
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "status": "active"
    })


@app.post("/professional-promotions/<int:promotion_id>/click")
def click_professional_promotion(promotion_id):
    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "Login required."
        }), 401

    conn = get_db()

    delivery = conn.execute(
        """
        SELECT
            id,
            promotion_id,
            viewer_id,
            clicked
        FROM promotion_deliveries
        WHERE promotion_id = ?
          AND viewer_id = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (
            promotion_id,
            session["user_id"]
        )
    ).fetchone()

    if not delivery:
        conn.close()

        return jsonify({
            "success": False,
            "error": "Promotion delivery not found."
        }), 404

    if delivery["clicked"]:
        conn.close()

        return jsonify({
            "success": True,
            "already_clicked": True
        })

    conn.execute(
        """
        UPDATE promotion_deliveries
        SET clicked = 1
        WHERE id = ?
        """,
        (delivery["id"],)
    )

    conn.execute(
        """
        UPDATE promotions
        SET clicks = clicks + 1
        WHERE id = ?
        """,
        (promotion_id,)
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "already_clicked": False
    })


@app.post("/professional-promotions/<int:promotion_id>/pause")
def pause_professional_promotion(promotion_id):
    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "You must be logged in."
        }), 401

    conn = get_db()

    promotion = conn.execute(
        """
        SELECT id, status
        FROM promotions
        WHERE id = ?
          AND user_id = ?
        """,
        (promotion_id, session["user_id"])
    ).fetchone()

    if not promotion:
        conn.close()
        return jsonify({
            "success": False,
            "error": "Promotion not found."
        }), 404

    conn.execute(
        """
        UPDATE promotions
        SET status = 'paused'
        WHERE id = ?
          AND user_id = ?
        """,
        (promotion_id, session["user_id"])
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "status": "paused"
    })


@app.route("/professional-tools")
def professional_tools():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        """
        SELECT
            username,
            name,
            account_type,
            is_blue_verified,
            is_verified
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    conn.close()

    return render_template(
        "professional_tools.html",
        user=user
    )


@app.route("/edit-profile", methods=["GET", "POST"])
def edit_profile():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    error = None
    success = None

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        bio = request.form.get("bio", "").strip()
        website = request.form.get("website", "").strip()
        gender = request.form.get("gender", "").strip()

        show_account_suggestions = (
            1 if request.form.get("show_account_suggestions") == "on" else 0
        )

        current_user = conn.execute(
            """
            SELECT username, email, profile_picture
            FROM users
            WHERE id = ?
            """,
            (session["user_id"],)
        ).fetchone()

        if not username or not email:
            error = "Username and email are required."

        else:

            # Only check for duplicates if the username or email
            # is actually being changed.
            if (
                username.lower() != current_user["username"].lower()
                or email.lower() != current_user["email"].lower()
            ):

                existing = conn.execute(
                    """
                    SELECT id
                    FROM users
                    WHERE id != ?
                    AND (
                        LOWER(username) = LOWER(?)
                        OR LOWER(email) = LOWER(?)
                    )
                    LIMIT 1
                    """,
                    (
                        session["user_id"],
                        username,
                        email
                    )
                ).fetchone()

                if existing:
                    error = "That username or email is already being used."

            if not error:

                profile_picture = request.files.get("profile_picture")
                new_picture = None

                if profile_picture and profile_picture.filename:

                    import uuid
                    from werkzeug.utils import secure_filename

                    filename = secure_filename(profile_picture.filename)

                    extension = (
                        filename.rsplit(".", 1)[1].lower()
                        if "." in filename
                        else ""
                    )

                    allowed_extensions = {
                        "jpg",
                        "jpeg",
                        "png",
                        "gif",
                        "webp"
                    }

                    if extension not in allowed_extensions:

                        error = (
                            "Please upload a JPG, PNG, GIF, or WEBP image."
                        )

                    else:

                        new_picture = (
                            f"{uuid.uuid4().hex}.{extension}"
                        )

                        profile_folder = os.path.join(
                            app.config["UPLOAD_FOLDER"],
                            "profile"
                        )

                        os.makedirs(
                            profile_folder,
                            exist_ok=True
                        )

                        profile_picture.save(
                            os.path.join(
                                profile_folder,
                                new_picture
                            )
                        )

                if not error:

                    if new_picture:

                        conn.execute(
                            """
                            UPDATE users
                            SET name = ?,
                                username = ?,
                                email = ?,
                                bio = ?,
                                website = ?,
                                gender = ?,
                                show_account_suggestions = ?,
                                profile_picture = ?
                            WHERE id = ?
                            """,
                            (
                                name,
                                username,
                                email,
                                bio,
                                website,
                                gender,
                                show_account_suggestions,
                                new_picture,
                                session["user_id"]
                            )
                        )

                    else:

                        conn.execute(
                            """
                            UPDATE users
                            SET name = ?,
                                username = ?,
                                email = ?,
                                bio = ?,
                                website = ?,
                                gender = ?,
                                show_account_suggestions = ?
                            WHERE id = ?
                            """,
                            (
                                name,
                                username,
                                email,
                                bio,
                                website,
                                gender,
                                show_account_suggestions,
                                session["user_id"]
                            )
                        )

                    conn.commit()

                    session["username"] = username
                    success = "Profile updated successfully."

    user = conn.execute(
        """
        SELECT
            id,
            name,
            username,
            email,
            bio,
            profile_picture,
            website,
            gender,
            show_account_suggestions
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    conn.close()

    return render_template(
        "edit_profile.html",
        user=user,
        error=error,
        success=success
    )


@app.route("/verified")
def verified():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        """
        SELECT
            id,
            username,
            name,
            profile_picture,
            is_blue_verified
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    conn.close()

    if not user:
        session.clear()
        return redirect(url_for("login"))

    return render_template(
        "verified.html",
        user=user
    )


@app.route("/security")
def security():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        """
        SELECT id, username, email, email_verified, is_verified
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    conn.close()

    if not user:
        session.clear()
        return redirect(url_for("login"))

    return render_template(
        "security.html",
        user=user
    )


@app.route("/login-activity")
def login_activity():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    activities = conn.execute(
        """
        SELECT username, login_time, device, ip_address, location
        FROM login_activity
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 20
        """,
        (session["user_id"],)
    ).fetchall()

    conn.close()

    return render_template(
        "login_activity.html",
        activities=activities
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/settings", methods=["GET", "POST"])
def settings():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    if request.method == "POST":

        # Profile picture upload
        profile_picture = request.files.get("profile_picture")

        if profile_picture and profile_picture.filename:

            allowed = {"png", "jpg", "jpeg", "gif", "webp"}
            extension = profile_picture.filename.rsplit(".", 1)[-1].lower()

            if extension not in allowed:
                conn.close()
                return "Please upload a PNG, JPG, JPEG, GIF, or WEBP image."

            os.makedirs("static/uploads/profile", exist_ok=True)

            filename = str(uuid.uuid4()) + "." + extension

            profile_picture.save(
                os.path.join(
                    "static/uploads/profile",
                    filename
                )
            )

            conn.execute(
                """
                UPDATE users
                SET profile_picture = ?
                WHERE id = ?
                """,
                (
                    filename,
                    session["user_id"]
                )
            )

            conn.commit()

        name = request.form.get("name", "").strip()

        bio = request.form.get("bio", "").strip()

        theme = request.form.get("theme", "light").strip().lower()

        if theme not in ("light", "dark"):
            theme = "light"

        is_private = 1 if request.form.get("is_private") == "on" else 0
        email_notifications = 1 if request.form.get("email_notifications") == "on" else 0
        push_notifications = 1 if request.form.get("push_notifications") == "on" else 0
        allow_messages = 1 if request.form.get("allow_messages") == "on" else 0
        allow_comments = 1 if request.form.get("allow_comments") == "on" else 0

        conn.execute(
            """
            UPDATE users
            SET name = ?,
                bio = ?,
                is_private = ?,
                email_notifications = ?,
                push_notifications = ?,
                allow_messages = ?,
                allow_comments = ?,
                theme = ?
            WHERE id = ?
            """,
            (
                name,
                bio,
                is_private,
                email_notifications,
                push_notifications,
                allow_messages,
                allow_comments,
                theme,
                session["user_id"]
            )
        )

        conn.commit()

        print("Saved theme:", theme)

    user = conn.execute(
        """
        SELECT username,
               name,
               email,
               bio,
               profile_picture,
               is_private,
               email_notifications,
               push_notifications,
                              allow_messages,
               allow_comments,
               allow_mentions,
               allow_tags,
               theme,
               is_admin,
               notify_likes,
               notify_comments,
               notify_followers,
               notify_follow_requests,
               notify_messages,
               notify_mentions,
               notify_tags,
               notify_stories,
               notify_reposts,
               notify_announcements
        FROM users
        WHERE id = ?
        """,
        (session["user_id"],)
    ).fetchone()

    conn.close()

    return render_template(
        "settings.html",
        user=user
    )


@app.route("/switch-theme", methods=["POST"])
def switch_theme():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db()

    user = conn.execute(
        "SELECT theme FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    if not user:
        conn.close()
        return redirect(url_for("home"))

    current_theme = user["theme"] or "light"
    new_theme = "dark" if current_theme == "light" else "light"

    conn.execute(
        "UPDATE users SET theme = ? WHERE id = ?",
        (new_theme, session["user_id"])
    )

    conn.commit()
    conn.close()

    return redirect(request.referrer or url_for("home"))



@app.route("/update-privacy-setting", methods=["POST"])
def update_privacy_setting():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "Login required."
        }), 401

    data = request.get_json(silent=True) or {}

    setting = data.get("setting")
    value = data.get("value")

    allowed_settings = {
        "is_private",
        "allow_messages",
        "allow_comments",
        "allow_mentions",
        "allow_tags"
    }

    if setting not in allowed_settings:
        return jsonify({
            "success": False,
            "error": "Invalid privacy setting."
        }), 400

    value = 1 if value else 0

    conn = get_db()

    conn.execute(
        f"""
        UPDATE users
        SET {setting} = ?
        WHERE id = ?
        """,
        (value, session["user_id"])
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "setting": setting,
        "value": value
    })


@app.route("/update-notification-setting", methods=["POST"])
def update_notification_setting():

    if "user_id" not in session:
        return jsonify({
            "success": False,
            "error": "Login required."
        }), 401

    data = request.get_json(silent=True) or {}

    setting = data.get("setting")
    value = data.get("value")

    allowed_settings = {
        "email_notifications",
        "push_notifications",
        "notify_likes",
        "notify_comments",
        "notify_followers",
        "notify_follow_requests",
        "notify_messages",
        "notify_mentions",
        "notify_tags",
        "notify_stories",
        "notify_reposts",
        "notify_announcements"
    }

    if setting not in allowed_settings:
        return jsonify({
            "success": False,
            "error": "Invalid notification setting."
        }), 400

    value = 1 if value else 0

    if "user_id" not in session:
        return {"unread_notifications": 0}

    conn = get_db()

    conn.execute(
        f"""
        UPDATE users
        SET {setting} = ?
        WHERE id = ?
        """,
        (value, session["user_id"])
    )

    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "setting": setting,
        "value": value
    })



if __name__ == "__main__":
    init_db()
    app.run(
        debug=True,
        host="0.0.0.0",
        port=5000,
        ssl_context=("certs/frameup-cert.pem", "certs/frameup-key.pem")
    )
    
   
