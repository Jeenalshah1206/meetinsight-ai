
import os
import secrets
from datetime import datetime, timezone

# LOCAL DEVELOPMENT ONLY
# Remove when deploying with HTTPS.
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from dotenv import load_dotenv
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build


# --------------------------------------------------
# 1. LOAD CONFIGURATION
# --------------------------------------------------

load_dotenv()

app = FastAPI(
    title="MeetInsight AI",
    description="Google Meet Meeting Information Backend",
    version="1.0.0"
)

CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI")
SESSION_SECRET = os.getenv("SESSION_SECRET")

if not all([CLIENT_ID, CLIENT_SECRET, REDIRECT_URI, SESSION_SECRET]):
    raise RuntimeError("Missing Google OAuth configuration in .env")

# Temporary local-development credential storage
user_credentials = {}

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=False
)

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/calendar.events.readonly",
    "https://www.googleapis.com/auth/meetings.space.readonly"
]


# --------------------------------------------------
# 2. HELPER FUNCTIONS
# --------------------------------------------------

def create_oauth_flow():
    client_config = {
        "web": {
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [REDIRECT_URI]
        }
    }

    return Flow.from_client_config(
        client_config,
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI
    )


def get_credentials(request: Request):
    account_id = request.session.get("account_id")

    if not account_id or account_id not in user_credentials:
        raise HTTPException(
            status_code=401,
            detail="Please connect your Google account first."
        )

    return user_credentials[account_id]


def get_meet_link(event):
    meet_link = event.get("hangoutLink")

    if not meet_link:
        conference_data = event.get("conferenceData", {})

        for entry in conference_data.get("entryPoints", []):
            uri = entry.get("uri", "")

            if "meet.google.com" in uri:
                return uri

    return meet_link


def parse_google_time(value):
    if not value:
        return None

    return datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )


def get_duration_seconds(start_time, end_time=None):
    start = parse_google_time(start_time)

    if not start:
        return None

    end = parse_google_time(end_time) if end_time else datetime.now(timezone.utc)

    return max(0, round((end - start).total_seconds()))


# --------------------------------------------------
# 3. HOME AND HEALTH
# --------------------------------------------------

@app.get("/")
def home():
    return {
        "message": "Welcome to MeetInsight AI Backend",
        "status": "Running"
    }


@app.get("/health")
def health_check():
    return {
        "application": "MeetInsight AI",
        "status": "Healthy"
    }


# --------------------------------------------------
# 4. GOOGLE LOGIN
# --------------------------------------------------

@app.get("/auth/google/login")
def google_login(request: Request):

    flow = create_oauth_flow()

    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent"
    )

    request.session["oauth_state"] = state
    request.session["code_verifier"] = flow.code_verifier

    return RedirectResponse(authorization_url)


# --------------------------------------------------
# 5. GOOGLE OAUTH CALLBACK
# --------------------------------------------------

@app.get("/auth/google/callback")
def google_callback(request: Request):

    error = request.query_params.get("error")

    if error:
        raise HTTPException(
            status_code=400,
            detail=f"Google authorization failed: {error}"
        )

    saved_state = request.session.get("oauth_state")
    returned_state = request.query_params.get("state")

    if not saved_state or saved_state != returned_state:
        raise HTTPException(
            status_code=400,
            detail="Invalid OAuth state. Please login again."
        )

    flow = create_oauth_flow()
    flow.state = saved_state
    flow.code_verifier = request.session.get("code_verifier")

    if not flow.code_verifier:
        raise HTTPException(
            status_code=400,
            detail="Missing PKCE code verifier. Please login again."
        )

    try:
        flow.fetch_token(
            authorization_response=str(request.url)
        )

    except Exception as e:
        print("OAUTH TOKEN ERROR:", repr(e))

        raise HTTPException(
            status_code=400,
            detail=f"Token exchange failed: {type(e).__name__}"
        )

    credentials = flow.credentials

    try:
        user_info = build(
            "oauth2",
            "v2",
            credentials=credentials,
            cache_discovery=False
        ).userinfo().get().execute()

    except Exception as e:
        print("USER INFO ERROR:", repr(e))

        raise HTTPException(
            status_code=400,
            detail="Could not retrieve Google account information."
        )

    account_id = secrets.token_urlsafe(32)

    user_credentials[account_id] = credentials
    request.session["account_id"] = account_id

    request.session.pop("oauth_state", None)
    request.session.pop("code_verifier", None)

    return {
        "message": "Google account connected successfully!",
        "email": user_info.get("email"),
        "status": "Connected"
    }


# --------------------------------------------------
# 6. GOOGLE CONNECTION STATUS
# --------------------------------------------------

@app.get("/auth/google/status")
def google_status(request: Request):

    account_id = request.session.get("account_id")

    if account_id and account_id in user_credentials:
        return {
            "connected": True,
            "message": "Google account is connected."
        }

    return {
        "connected": False,
        "message": "No Google account connected."
    }


# --------------------------------------------------
# 7. FETCH UPCOMING GOOGLE MEET MEETINGS
# --------------------------------------------------

@app.get("/calendar/upcoming")
def get_upcoming_meetings(request: Request):

    credentials = get_credentials(request)

    try:
        calendar_service = build(
            "calendar",
            "v3",
            credentials=credentials,
            cache_discovery=False
        )

        now = datetime.now(timezone.utc).isoformat()

        result = calendar_service.events().list(
            calendarId="primary",
            timeMin=now,
            maxResults=100,
            singleEvents=True,
            orderBy="startTime"
        ).execute()

        meetings = []

        for event in result.get("items", []):

            meet_link = get_meet_link(event)

            if not meet_link:
                continue

            meetings.append({
                "event_id": event.get("id"),
                "title": event.get("summary", "Untitled Meeting"),
                "start": event.get("start"),
                "end": event.get("end"),
                "organizer": event.get("organizer"),
                "attendees": event.get("attendees", []),
                "meet_link": meet_link,
                "status": event.get("status")
            })

        return {
            "total_meetings": len(meetings),
            "meetings": meetings
        }

    except Exception as e:
        print("UPCOMING CALENDAR ERROR:", repr(e))

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve upcoming calendar meetings."
        )


# --------------------------------------------------
# 8. FETCH PAST GOOGLE MEET MEETINGS
# --------------------------------------------------

@app.get("/calendar/past")
def get_past_meetings(request: Request):

    credentials = get_credentials(request)

    try:
        calendar_service = build(
            "calendar",
            "v3",
            credentials=credentials,
            cache_discovery=False
        )

        now = datetime.now(timezone.utc).isoformat()

        result = calendar_service.events().list(
            calendarId="primary",
            timeMax=now,
            maxResults=100,
            singleEvents=True,
            orderBy="startTime"
        ).execute()

        meetings = []

        for event in result.get("items", []):

            meet_link = get_meet_link(event)

            if not meet_link:
                continue

            meetings.append({
                "event_id": event.get("id"),
                "title": event.get("summary", "Untitled Meeting"),
                "start": event.get("start"),
                "end": event.get("end"),
                "organizer": event.get("organizer"),
                "attendees": event.get("attendees", []),
                "meet_link": meet_link,
                "status": event.get("status")
            })

        return {
            "total_past_meetings": len(meetings),
            "meetings": meetings
        }

    except Exception as e:
        print("PAST CALENDAR ERROR:", repr(e))

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve past calendar meetings."
        )


# --------------------------------------------------
# 9. FETCH ONGOING GOOGLE MEET MEETINGS
# --------------------------------------------------

@app.get("/calendar/ongoing")
def get_ongoing_meetings(request: Request):

    credentials = get_credentials(request)

    try:
        calendar_service = build(
            "calendar",
            "v3",
            credentials=credentials,
            cache_discovery=False
        )

        now = datetime.now(timezone.utc)

        result = calendar_service.events().list(
            calendarId="primary",
            timeMax=now.isoformat(),
            maxResults=100,
            singleEvents=True,
            orderBy="startTime"
        ).execute()

        meetings = []

        for event in result.get("items", []):

            if event.get("status") == "cancelled":
                continue

            start = event.get("start", {})
            end = event.get("end", {})

            start_time = start.get("dateTime")
            end_time = end.get("dateTime")

            if not start_time or not end_time:
                continue

            start_dt = parse_google_time(start_time)
            end_dt = parse_google_time(end_time)

            if not (start_dt <= now < end_dt):
                continue

            meet_link = get_meet_link(event)

            if not meet_link:
                continue

            meetings.append({
                "event_id": event.get("id"),
                "title": event.get("summary", "Untitled Meeting"),
                "start": start,
                "end": end,
                "organizer": event.get("organizer"),
                "attendees": event.get("attendees", []),
                "meet_link": meet_link,
                "status": event.get("status")
            })

        return {
            "total_ongoing_meetings": len(meetings),
            "meetings": meetings
        }

    except Exception as e:
        print("ONGOING CALENDAR ERROR:", repr(e))

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve ongoing calendar meetings."
        )


# --------------------------------------------------
# 10. FETCH GOOGLE MEET CONFERENCE RECORDS
# --------------------------------------------------

@app.get("/meet/conferences")
def get_meet_conferences(request: Request):

    credentials = get_credentials(request)

    try:
        meet_service = build(
            "meet",
            "v2",
            credentials=credentials,
            cache_discovery=False
        )

        conferences = []
        page_token = None

        while True:

            params = {"pageSize": 100}

            if page_token:
                params["pageToken"] = page_token

            response = meet_service.conferenceRecords().list(
                **params
            ).execute()

            conferences.extend(
                response.get("conferenceRecords", [])
            )

            page_token = response.get("nextPageToken")

            if not page_token:
                break

        return {
            "total_conferences": len(conferences),
            "conferences": conferences
        }

    except Exception as e:
        print("MEET CONFERENCE ERROR:", repr(e))

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve Google Meet conference records."
        )


# --------------------------------------------------
# 11. FETCH MEETING ATTENDANCE AND PARTICIPANT SESSIONS
# --------------------------------------------------

@app.get("/meet/conferences/{conference_id}/attendance")
def get_meeting_attendance(
    conference_id: str,
    request: Request
):

    credentials = get_credentials(request)

    try:
        meet_service = build(
            "meet",
            "v2",
            credentials=credentials,
            cache_discovery=False
        )

        conference_name = f"conferenceRecords/{conference_id}"

        # ------------------------------------------
        # A. FETCH CONFERENCE DETAILS
        # ------------------------------------------

        conference = meet_service.conferenceRecords().get(
            name=conference_name
        ).execute()

        meeting_start = conference.get("startTime")
        meeting_end = conference.get("endTime")

        meeting_duration = get_duration_seconds(
            meeting_start,
            meeting_end
        )

        meeting_status = (
            "Ongoing" if not meeting_end else "Completed"
        )

        # ------------------------------------------
        # B. FETCH ALL PARTICIPANTS
        # ------------------------------------------

        participants = []
        page_token = None

        while True:

            params = {
                "parent": conference_name,
                "pageSize": 100
            }

            if page_token:
                params["pageToken"] = page_token

            result = (
                meet_service.conferenceRecords()
                .participants()
                .list(**params)
                .execute()
            )

            participants.extend(
                result.get("participants", [])
            )

            page_token = result.get("nextPageToken")

            if not page_token:
                break

        attendance = []

        # ------------------------------------------
        # C. FETCH SESSIONS FOR EACH PARTICIPANT
        # ------------------------------------------

        for participant in participants:

            participant_name = participant.get("name")

            sessions = []
            session_page_token = None

            while True:

                params = {
                    "parent": participant_name,
                    "pageSize": 100
                }

                if session_page_token:
                    params["pageToken"] = session_page_token

                session_result = (
                    meet_service.conferenceRecords()
                    .participants()
                    .participantSessions()
                    .list(**params)
                    .execute()
                )

                sessions.extend(
                    session_result.get("participantSessions", [])
                )

                session_page_token = session_result.get(
                    "nextPageToken"
                )

                if not session_page_token:
                    break

            # --------------------------------------
            # D. CALCULATE INDIVIDUAL SESSION TIMES
            # --------------------------------------

            session_details = []
            total_duration = 0
            ongoing_sessions = 0

            for session in sessions:

                session_start = session.get("startTime")
                session_end = session.get("endTime")

                duration = get_duration_seconds(
                    session_start,
                    session_end
                )

                if duration is not None:
                    total_duration += duration

                if not session_end:
                    ongoing_sessions += 1

                session_details.append({
                    "session_id": session.get("name"),
                    "join_time": session_start,
                    "leave_time": session_end,
                    "duration_seconds": duration,
                    "duration_minutes": (
                        round(duration / 60, 2)
                        if duration is not None else None
                    ),
                    "status": (
                        "Ongoing" if not session_end else "Completed"
                    )
                })

            # --------------------------------------
            # E. PARTICIPANT INFORMATION
            # --------------------------------------

            signed_in_user = participant.get("signedinUser", {})
            anonymous_user = participant.get("anonymousUser", {})

            display_name = (
                signed_in_user.get("displayName")
                or anonymous_user.get("displayName")
            )

            attendance.append({
                "participant_id": participant_name,
                "display_name": display_name,
                "participant_type": (
                    "Signed-in user"
                    if signed_in_user
                    else "Anonymous user"
                ),
                "first_join_time": participant.get(
                    "earliestStartTime"
                ),
                "last_leave_time": participant.get(
                    "latestEndTime"
                ),
                "total_join_count": len(sessions),
                "ongoing_sessions": ongoing_sessions,
                "total_duration_seconds": total_duration,
                "total_duration_minutes": round(
                    total_duration / 60, 2
                ),
                "sessions": session_details
            })

        # ------------------------------------------
        # F. FINAL RESPONSE
        # ------------------------------------------

        return {
            "conference_id": conference_id,
            "meeting_start": meeting_start,
            "meeting_end": meeting_end,
            "meeting_status": meeting_status,
            "meeting_duration_seconds": meeting_duration,
            "meeting_duration_minutes": (
                round(meeting_duration / 60, 2)
                if meeting_duration is not None else None
            ),
            "total_participants": len(attendance),
            "participants": attendance
        }

    except Exception as e:
        print("ATTENDANCE API ERROR:", repr(e))

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve meeting attendance."
        )
