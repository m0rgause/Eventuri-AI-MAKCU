"""
EVENTURI-AI Web Server
FastAPI backend for remote control from PC 2 (Gaming PC)
"""

import os
import sys
import asyncio
import json
from typing import Dict, Any, List, Set
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import config
from mouse import connect_to_makcu, test_move, Mouse
import main
from main import start_aimbot, stop_aimbot, is_aimbot_running, reload_model, get_model_classes, get_model_size
from detection import load_model

# ============================================================================
# Pydantic Models for API
# ============================================================================

class ConfigUpdate(BaseModel):
    """Partial config update model"""
    data: Dict[str, Any]

class ModelSelect(BaseModel):
    """Model selection request"""
    model_name: str

class StatusResponse(BaseModel):
    """Status response model"""
    fps: float
    aimbot_running: bool
    aimbot_status: str
    device_connected: bool
    device_status: str
    model_name: str
    model_size: int
    model_classes: List[str]

# ============================================================================
# WebSocket Connection Manager
# ============================================================================

class ConnectionManager:
    """Manages WebSocket connections for real-time updates"""
    
    def __init__(self):
        self.active_connections: Set[WebSocket] = set()
        self._broadcast_task = None
    
    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.add(websocket)
        print(f"[WS] Client connected. Total: {len(self.active_connections)}")
    
    def disconnect(self, websocket: WebSocket):
        self.active_connections.discard(websocket)
        print(f"[WS] Client disconnected. Total: {len(self.active_connections)}")
    
    async def broadcast(self, message: dict):
        """Send message to all connected clients"""
        if not self.active_connections:
            return
        
        message_json = json.dumps(message)
        disconnected = set()
        
        for connection in self.active_connections:
            try:
                await connection.send_text(message_json)
            except Exception:
                disconnected.add(connection)
        
        # Clean up disconnected clients
        self.active_connections -= disconnected
    
    async def start_status_broadcast(self):
        """Background task to broadcast status updates"""
        while True:
            try:
                status = {
                    "type": "status",
                    "data": {
                        "fps": round(main.fps, 1),
                        "aimbot_running": is_aimbot_running(),
                        "aimbot_status": config.aimbot_status_msg,
                        "device_connected": config.makcu_connected,
                        "device_status": config.makcu_status_msg,
                    }
                }
                await self.broadcast(status)
            except Exception as e:
                print(f"[WS] Broadcast error: {e}")
            
            await asyncio.sleep(0.2)  # 5 updates per second

manager = ConnectionManager()

# ============================================================================
# FastAPI App Setup
# ============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events"""
    # Startup: Start status broadcast
    task = asyncio.create_task(manager.start_status_broadcast())
    print("[Server] Started status broadcast task")
    yield
    # Shutdown: Cancel broadcast task
    task.cancel()
    print("[Server] Stopped status broadcast task")

app = FastAPI(
    title="EVENTURI-AI Remote Control",
    description="Web API for controlling EVENTURI-AI aimbot from PC 2",
    version="1.0.0",
    lifespan=lifespan
)

# CORS middleware for cross-origin requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static files (web frontend)
web_dir = os.path.join(os.path.dirname(__file__), "web")
if os.path.exists(web_dir):
    app.mount("/static", StaticFiles(directory=web_dir), name="static")

# ============================================================================
# Routes - Static Files
# ============================================================================

@app.get("/")
async def root():
    """Serve the main dashboard"""
    index_path = os.path.join(web_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"message": "EVENTURI-AI Web Server is running. Web UI not found."}

@app.get("/favicon.ico")
async def favicon():
    """Serve favicon"""
    favicon_path = os.path.join(web_dir, "favicon.ico")
    if os.path.exists(favicon_path):
        return FileResponse(favicon_path)
    raise HTTPException(status_code=404)

# ============================================================================
# Routes - Config API
# ============================================================================

@app.get("/api/config")
async def get_config():
    """Get current configuration"""
    return JSONResponse(content=config.to_dict())

@app.put("/api/config")
async def update_config(update: ConfigUpdate):
    """Update configuration (partial update)"""
    try:
        config.from_dict(update.data)
        # Broadcast config change to all clients
        await manager.broadcast({
            "type": "config_update",
            "data": update.data
        })
        return {"success": True, "message": "Config updated"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# ============================================================================
# Routes - Status API
# ============================================================================

@app.get("/api/status")
async def get_status():
    """Get current aimbot and device status"""
    return {
        "fps": round(main.fps, 1),
        "aimbot_running": is_aimbot_running(),
        "aimbot_status": config.aimbot_status_msg,
        "device_connected": config.makcu_connected,
        "device_status": config.makcu_status_msg,
        "model_name": os.path.basename(config.model_path),
        "model_size": config.model_file_size,
        "model_classes": config.model_classes if hasattr(config, 'model_classes') else [],
    }

# ============================================================================
# Routes - Aimbot Control
# ============================================================================

@app.post("/api/aimbot/start")
async def api_start_aimbot():
    """Start the aimbot"""
    try:
        start_aimbot()
        return {"success": True, "message": "Aimbot started"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/aimbot/stop")
async def api_stop_aimbot():
    """Stop the aimbot"""
    try:
        stop_aimbot()
        return {"success": True, "message": "Aimbot stopped"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# Routes - Device Control
# ============================================================================

@app.post("/api/device/connect")
async def api_connect_device():
    """Connect to MAKCU device"""
    import mouse  # Import module to access current state
    try:
        success = connect_to_makcu()
        
        # Sync config with actual connection state from mouse module
        # Access mouse.is_connected AFTER connect_to_makcu() runs
        config.makcu_connected = mouse.is_connected
        if success and mouse.makcu is not None:
            # Get device info for status message
            port_name = mouse.makcu.port if hasattr(mouse.makcu, 'port') else "Unknown"
            config.makcu_status_msg = f"Connected @ {port_name}"
        elif not success:
            config.makcu_status_msg = "Connection failed"
        
        # Broadcast status update immediately to all clients
        await manager.broadcast({
            "type": "status",
            "data": {
                "fps": round(main.fps, 1),
                "aimbot_running": is_aimbot_running(),
                "aimbot_status": config.aimbot_status_msg,
                "device_connected": config.makcu_connected,
                "device_status": config.makcu_status_msg,
            }
        })
        return {
            "success": success,
            "connected": config.makcu_connected,
            "status": config.makcu_status_msg
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/device/test")
async def api_test_device():
    """Test mouse movement"""
    try:
        test_move()
        return {"success": True, "message": "Test move executed"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# Routes - Model Management
# ============================================================================

@app.get("/api/models")
async def get_models():
    """List available AI models"""
    try:
        models = config.list_models()
        return {"models": models}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/model/select")
async def select_model(request: ModelSelect):
    """Select and load an AI model"""
    try:
        model_path = os.path.join(config.models_dir, request.model_name)
        if not os.path.exists(model_path):
            raise HTTPException(status_code=404, detail=f"Model not found: {request.model_name}")
        
        config.model_path = model_path
        reload_model(model_path)
        
        return {
            "success": True,
            "model_name": request.model_name,
            "model_size": get_model_size(model_path),
            "classes": get_model_classes(model_path)
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/model/classes")
async def get_classes():
    """Get classes from current model"""
    try:
        classes = get_model_classes(config.model_path)
        return {"classes": classes}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# Routes - Profile Management
# ============================================================================

@app.post("/api/profile/save")
async def save_profile():
    """Save current profile"""
    try:
        config.save()
        return {"success": True, "message": "Profile saved"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/profile/load")
async def load_profile():
    """Load saved profile"""
    try:
        config.load()
        
        # Auto-load the model from profile if path exists
        model_loaded = False
        model_classes = []
        if hasattr(config, 'model_path') and config.model_path:
            import os
            # Handle both relative and absolute paths
            # Extract just the model filename and join with current models_dir
            model_filename = os.path.basename(config.model_path)
            absolute_model_path = os.path.join(config.models_dir, model_filename)
            
            if os.path.exists(absolute_model_path):
                try:
                    # Update config with absolute path
                    config.model_path = absolute_model_path
                    reload_model(absolute_model_path)
                    model_classes = get_model_classes(absolute_model_path)
                    model_loaded = True
                    print(f"[Profile] Model loaded: {model_filename} with classes: {model_classes}")
                except Exception as model_err:
                    print(f"[Profile] Failed to load model: {model_err}")
            else:
                print(f"[Profile] Model not found: {absolute_model_path}")
        
        # Broadcast full config after load
        await manager.broadcast({
            "type": "config_full",
            "data": config.to_dict()
        })
        return {
            "success": True, 
            "message": "Profile loaded" + (" (model loaded)" if model_loaded else ""),
            "config": config.to_dict(),
            "model_classes": model_classes
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/profile/reset")
async def reset_profile():
    """Reset to default settings"""
    try:
        config.reset_to_defaults()
        # Broadcast full config after reset
        await manager.broadcast({
            "type": "config_full",
            "data": config.to_dict()
        })
        return {"success": True, "message": "Profile reset", "config": config.to_dict()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# WebSocket Endpoint
# ============================================================================

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket for real-time bidirectional communication"""
    await manager.connect(websocket)
    
    # Send initial config
    try:
        await websocket.send_json({
            "type": "config_full",
            "data": config.to_dict()
        })
    except Exception:
        pass
    
    try:
        while True:
            # Receive messages from client
            data = await websocket.receive_json()
            
            if data.get("type") == "config_update":
                # Update config from client
                config.from_dict(data.get("data", {}))
                # Broadcast to other clients
                await manager.broadcast({
                    "type": "config_update",
                    "data": data.get("data", {})
                })
            
            elif data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
                
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        print(f"[WS] Error: {e}")
        manager.disconnect(websocket)

# ============================================================================
# Main Entry Point
# ============================================================================

def get_local_ip():
    """Get local IP address for display"""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

if __name__ == "__main__":
    local_ip = get_local_ip()
    port = 8000
    
    print("=" * 60)
    print("  EVENTURI-AI Web Remote Control Server")
    print("=" * 60)
    print(f"\n  Local access:   http://localhost:{port}")
    print(f"  Network access: http://{local_ip}:{port}")
    print(f"\n  Open this URL on PC 2 (Gaming PC) to control the aimbot")
    print("=" * 60)
    
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info"
    )
