import subprocess
import sys

def run_setup():
    print("Installing requirements...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], check=True)

    print("Installing Playwright browsers...")
    subprocess.run([sys.executable, "-m", "playwright", "install"], check=True)

    print("\n✅ Setup complete! Run 'python main.py' or start_ruvi.bat to start Ruvi AI.")

if __name__ == '__main__':
    run_setup()

