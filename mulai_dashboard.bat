@echo off
rem Menyalakan seluruh dashboard: backend + aliran data live + frontend, lalu membuka browser.
rem Taruh file ini di folder magang_ahm (folder yang berisi backend, frontend, dan jalankan_live.py), lalu klik dua kali.
cd /d "%~dp0"

if not exist frontend\node_modules (
  echo Pertama kali: memasang paket frontend, tunggu sebentar...
  pushd frontend
  call npm install
  popd
)

start "Backend + Data Live" cmd /k python jalankan_live.py --backend
start "Frontend" cmd /k "cd frontend && npm run dev"

echo Menunggu server siap...
timeout /t 10 /nobreak >nul
start http://localhost:5173
echo Dashboard dibuka di browser. Untuk mematikan semuanya, tutup dua jendela hitam (Backend dan Frontend).