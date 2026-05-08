import threading
import sys
import webview
from app import app


def start_flask():
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
        use_reloader=False,
        threaded=True,
    )


if __name__ == "__main__":
    flask_thread = threading.Thread(target=start_flask, daemon=True)
    flask_thread.start()

    if getattr(sys, "frozen", False):
        app.debug = False

    webview.create_window("EduSense", "http://127.0.0.1:5000")
    webview.start()
