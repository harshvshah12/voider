# Voider

AI-native Windows desktop performance analyzer, causal log diagnostician, safe RAM/cache optimizer, and voice command HUD (`Ctrl+Shift+Space`).

## Architecture

```mermaid
flowchart LR
    HUD["Floating Voice HUD (Ctrl+Shift+Space)"] --> NLP["Hybrid NLP Engine (Fast Path + Gemini 2.5 Flash)"]
    CMD["In-App Command Bar (Ctrl+K)"] --> NLP
    TEL["1 Hz Win32 Telemetry + 15-Min Flight Recorder"] --> RPT["0-100 Vitality Report Engine"]
    LOG["Event Viewer & Settings Auditor"] --> RPT
    NLP --> GATE["Allowlisted Action Plan & Dry-Run Gate"]
    GATE --> OPT["Win32 Optimizer (Working Set, Standby, EcoQoS, 3-Tier Cache)"]
    OPT --> DB["SQLite Rollback Ledger (voider.db)"]
```

## Quick Start

1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`.
2. Install Node dependencies:
   ```powershell
   npm install
   ```
3. Run the backend test suite:
   ```powershell
   npm run test:backend
   ```
4. Launch the full desktop app (FastAPI + Vite + Electron):
   ```powershell
   npm run dev
   ```
