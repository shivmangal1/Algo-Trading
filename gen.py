from flask import Flask, request
from kiteconnect import KiteConnect
import webbrowser
import os
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

api_key = os.getenv("ZERODHA_API_KEY")
api_secret = os.getenv("ZERODHA_SECRET_KEY")

kite = KiteConnect(api_key=api_key)

# Login URL
login_url = kite.login_url()

@app.route("/token")
def login():
    request_token = request.args.get("request_token")

    if request_token:
        print("Request Token:", request_token)

        # Generate session
        data = kite.generate_session(
            request_token,
            api_secret=api_secret
        )

        access_token = data["access_token"]

        print("Access Token:", access_token)

        # Save access token
        with open("access_token.txt", "w") as f:
            f.write(access_token)

        return "Login Successful"

    return "No request token received"


if __name__ == "__main__":
    # Open browser automatically
    webbrowser.open(login_url)

    # Run local server
    app.run(port=6000)