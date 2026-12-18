import os
import sys
import time
import shutil
import urllib.request
import subprocess

def print_banner():
    print("=" * 65)
    print("        BORU LOCAL AI COMPANION - KHOI DONG HE THONG")
    print("=" * 65)

def find_ollama():
    # 1. Kiem tra thu muc LocalAppData
    local_app = os.environ.get("LOCALAPPDATA", "")
    default_path = os.path.join(local_app, "Programs", "Ollama", "ollama.exe")
    if os.path.exists(default_path):
        return default_path

    # 2. Kiem tra he thong PATH
    which_path = shutil.which("ollama")
    if which_path:
        return which_path

    return None

def is_ollama_running():
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags")
        with urllib.request.urlopen(req, timeout=2.0) as res:
            return res.status == 200
    except Exception:
        return False

def start_ollama_if_needed(ollama_exe):
    if is_ollama_running():
        print("[1/3] Dich vu Ollama: DA DANG CHAY.")
        return True

    print("[1/3] Dich vu Ollama chua bat. Dang tu dong khoi dong ngam...")
    ollama_dir = os.path.dirname(ollama_exe)
    app_exe = os.path.join(ollama_dir, "ollama app.exe")

    if os.path.exists(app_exe):
        subprocess.Popen([app_exe], creationflags=subprocess.DETACHED_PROCESS if sys.platform == "win32" else 0)
    else:
        subprocess.Popen([ollama_exe, "serve"], creationflags=subprocess.DETACHED_PROCESS if sys.platform == "win32" else 0)

    # Doi toi da 10 giay de Ollama san sang
    for _ in range(10):
        time.sleep(1)
        if is_ollama_running():
            print("      -> Ollama da khoi dong thanh cong!")
            return True

    print("      [Canh bao] Ollama chua phan hoi ngay, tiep tuc...")
    return False

def check_and_pull_model(ollama_exe):
    print("\n[2/3] Kiem tra mo hinh AI qwen3:4b...")
    try:
        result = subprocess.run([ollama_exe, "list"], capture_output=True, text=True, encoding="utf-8", errors="ignore")
        if "qwen3:4b" in result.stdout:
            print("      -> Mo hinh qwen3:4b DA CO SAN trong may!")
            return True
    except Exception as e:
        print(f"      Khong kiem tra duoc danh sach model: {e}")

    print("      Mo hinh 'qwen3:4b' chua co. Dang tu dong tai ve may...")
    print("      (Dung luong khoang 2.5GB - chi can tai 1 lan duy nhat!)")
    print("-" * 65)
    try:
        subprocess.run([ollama_exe, "pull", "qwen3:4b"], check=True)
        print("-" * 65)
        print("      -> Da tai xong mo hinh qwen3:4b thanh cong!")
        return True
    except Exception as e:
        print(f"      [Loi khi tai model]: {e}")
        return False

def main():
    print_banner()

    # 1. Tim Ollama
    ollama_exe = find_ollama()
    if not ollama_exe:
        print("\n[LOI] Khong tim thay Ollama tren may tinh!")
        print("Vui long tai va cai dat Ollama tai: https://ollama.com/download")
        input("\nNhan Enter de thoat...")
        sys.exit(1)

    # 2. Bat Ollama
    start_ollama_if_needed(ollama_exe)

    # 3. Kiem tra / Tai model
    check_and_pull_model(ollama_exe)

    # 4. Chay FastAPI Server
    print("\n[3/3] Dang khoi chay BORU AI Server (Port 8001)...")
    ai_server_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ai_server")
    sys.path.insert(0, ai_server_dir)
    os.chdir(ai_server_dir)

    print("=" * 65)
    print("   BORU AI SERVER DANG HOAT DONG:")
    print("   * Local URL:       http://localhost:8001")
    print("   * Kiem tra Health: http://localhost:8001/health")
    print("   * Swagger API:     http://localhost:8001/docs")
    print("   * Nhan Ctrl + C de dung server khi can.")
    print("=" * 65 + "\n")

    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8001, reload=False)

if __name__ == "__main__":
    main()
