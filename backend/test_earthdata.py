
import earthaccess

print("Connecting to NASA Earthdata...")

auth = earthaccess.login(
    strategy="interactive",
    persist=True
)

if auth.authenticated:
    print("NASA Earthdata authentication successful!")
    print("Your Python project is connected to NASA Earthdata.")
else:
    print("Authentication failed. Please check your credentials.")
