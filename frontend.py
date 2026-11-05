import streamlit as st
import requests
import base64
import urllib.parse

st.set_page_config(page_title="Simple Social", layout="wide")

# Initialize session state
if 'token' not in st.session_state:
    st.session_state.token = None
if 'user' not in st.session_state:
    st.session_state.user = None


def get_headers():
    """Get authorization headers with token"""
    if st.session_state.token:
        return {"Authorization": f"Bearer {st.session_state.token}"}
    return {}


API_URL = "http://localhost:8000"

ERROR_MESSAGES = {
    "LOGIN_BAD_CREDENTIALS": "Invalid email or password.",
    "REGISTER_USER_ALREADY_EXISTS": "An account with this email already exists. Try logging in.",
}


def api(method, path, timeout=30, **kwargs):
    """Send a request to the backend; returns None (after showing an error) if it is unreachable."""
    try:
        response = requests.request(method, f"{API_URL}{path}", headers=get_headers(), timeout=timeout, **kwargs)
    except requests.exceptions.ConnectionError:
        st.error("Can't reach the server. Make sure the backend is running on port 8000.")
        return None
    except requests.exceptions.Timeout:
        st.error("The server took too long to respond. Please try again.")
        return None

    if response.status_code == 401 and st.session_state.token:
        st.session_state.token = None
        st.session_state.user = None
        st.session_state.notice = "Your session expired. Please log in again."
        st.rerun()
    return response


def error_detail(response, default):
    """Turn a FastAPI error response into a readable message."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return default
    if isinstance(detail, str):
        return ERROR_MESSAGES.get(detail, detail)
    if isinstance(detail, dict):  # fastapi-users, e.g. weak password
        return detail.get("reason") or ERROR_MESSAGES.get(detail.get("code"), default)
    if isinstance(detail, list):  # 422 validation errors
        return "; ".join(e.get("msg", "") for e in detail) or default
    return default


def login_page():
    st.title("🚀 Welcome to Simple Social")

    notice = st.session_state.pop("notice", None)
    if notice:
        st.warning(notice)

    # Simple form with two buttons
    email = st.text_input("Email:")
    password = st.text_input("Password:", type="password")

    if email and password:
        col1, col2 = st.columns(2)

        with col1:
            if st.button("Login", type="primary", use_container_width=True):
                # Login using FastAPI Users JWT endpoint
                login_data = {"username": email, "password": password}
                response = api("POST", "/auth/jwt/login", data=login_data)

                if response is not None:
                    if response.status_code == 200:
                        token_data = response.json()
                        st.session_state.token = token_data["access_token"]

                        # Get user info
                        user_response = api("GET", "/users/me")
                        if user_response is not None:
                            if user_response.status_code == 200:
                                st.session_state.user = user_response.json()
                                st.rerun()
                            else:
                                st.error(error_detail(user_response, "Failed to get user info."))
                    else:
                        st.error(error_detail(response, "Login failed."))

        with col2:
            if st.button("Sign Up", type="secondary", use_container_width=True):
                # Register using FastAPI Users
                signup_data = {"email": email, "password": password}
                response = api("POST", "/auth/register", json=signup_data)

                if response is not None:
                    if response.status_code == 201:
                        st.success("Account created! Click Login now.")
                    else:
                        st.error(error_detail(response, "Registration failed."))
    else:
        st.info("Enter your email and password above")


def upload_page():
    st.title("📸 Share Something")

    uploaded_file = st.file_uploader("Choose media", type=['png', 'jpg', 'jpeg', 'mp4', 'avi', 'mov', 'mkv', 'webm'])
    caption = st.text_area("Caption:", placeholder="What's on your mind?")

    if uploaded_file and st.button("Share", type="primary"):
        with st.spinner("Uploading..."):
            files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
            data = {"caption": caption}
            response = api("POST", "/upload", files=files, data=data, timeout=300)

            if response is not None:
                if response.status_code == 200:
                    st.success("Posted!")
                    reset_feed()
                    st.rerun()
                else:
                    st.error(error_detail(response, "Upload failed."))


def encode_text_for_overlay(text):
    """Encode text for ImageKit overlay - base64 then URL encode"""
    if not text:
        return ""
    # Base64 encode the text
    base64_text = base64.b64encode(text.encode('utf-8')).decode('utf-8')
    # URL encode the result
    return urllib.parse.quote(base64_text)


def create_transformed_url(original_url, transformation_params, caption=None):
    if caption:
        encoded_caption = encode_text_for_overlay(caption)
        # Add text overlay at bottom with semi-transparent background
        text_overlay = f"l-text,ie-{encoded_caption},ly-N20,lx-20,fs-100,co-white,bg-000000A0,l-end"
        transformation_params = text_overlay

    if not transformation_params:
        return original_url

    parts = original_url.split("/")

    imagekit_id = parts[3]
    file_path = "/".join(parts[4:])
    base_url = "/".join(parts[:4])
    return f"{base_url}/tr:{transformation_params}/{file_path}"


PAGE_SIZE = 10


def reset_feed():
    st.session_state.feed_posts = []
    st.session_state.feed_offset = 0
    st.session_state.feed_has_more = True


def load_more_posts():
    """Fetch the next page; returns False (with the error shown) so the caller can stop and retry later."""
    response = api("GET", "/feed", params={"limit": PAGE_SIZE, "offset": st.session_state.feed_offset})
    if response is None:
        return False
    if response.status_code != 200:
        st.error(error_detail(response, "Failed to load feed."))
        return False
    data = response.json()
    st.session_state.feed_posts.extend(data["posts"])
    st.session_state.feed_offset = data["next_offset"]
    st.session_state.feed_has_more = data["has_more"]
    return True


def feed_page():
    st.title("🏠 Feed")

    if "feed_posts" not in st.session_state:
        reset_feed()
    if not st.session_state.feed_posts and st.session_state.feed_has_more:
        if not load_more_posts():
            return

    posts = st.session_state.feed_posts
    if not posts:
        st.info("No posts yet! Be the first to share something.")
        return

    for post in posts:
        st.markdown("---")

        # Header with user, date, and delete button (if owner)
        col1, col2 = st.columns([4, 1])
        with col1:
            st.markdown(f"**{post['email']}** • {post['created_at'][:10]}")
        with col2:
            if post.get('is_owner', False):
                if st.button("🗑️", key=f"delete_{post['id']}", help="Delete post"):
                    # Delete the post
                    response = api("DELETE", f"/posts/{post['id']}")
                    if response is not None:
                        if response.status_code == 200:
                            st.success("Post deleted!")
                            reset_feed()
                            st.rerun()
                        else:
                            st.error(error_detail(response, "Failed to delete post."))

        # Uniform media display with caption overlay
        caption = post.get('caption', '')
        if post['file_type'] == 'image':
            uniform_url = create_transformed_url(post['url'], "", caption)
            st.image(uniform_url, width=300)
        else:
            # For videos: specify only height to maintain aspect ratio + caption overlay
            uniform_video_url = create_transformed_url(post['url'], "w-400,h-200,cm-pad_resize,bg-blurred")
            st.video(uniform_video_url, width=300)
            st.caption(caption)

        st.markdown("")  # Space between posts

    if st.session_state.feed_has_more:
        if st.button("Load more", use_container_width=True):
            if load_more_posts():
                st.rerun()


# Main app logic
if st.session_state.user is None:
    login_page()
else:
    # Sidebar navigation
    st.sidebar.title(f"👋 Hi {st.session_state.user['email']}!")

    if st.sidebar.button("Logout"):
        st.session_state.user = None
        st.session_state.token = None
        reset_feed()
        st.rerun()

    st.sidebar.markdown("---")
    page = st.sidebar.radio("Navigate:", ["🏠 Feed", "📸 Upload"])

    if page == "🏠 Feed":
        feed_page()
    else:
        upload_page()