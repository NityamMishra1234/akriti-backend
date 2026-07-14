"""Entry point. Run with: uvicorn app.main:app --reload"""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core import database
from app.routes.auth import router as auth_router
from app.routes.voice import router as voice_router
from app.agents import handlers
from app.routes.agents_debug import router as debug_router
from fastapi.middleware.cors import CORSMiddleware


@asynccontextmanager
async def lifespan(_: FastAPI):
    await database.connect()   # startup
    yield
    await database.close()  
    
    

app = FastAPI(title="Voice Multi-Agent App - Step 1: Auth", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    
    allow_headers=["*"],
)# shutdown

app.include_router(auth_router)
app.include_router(voice_router)

# debugg

app.include_router(debug_router)


@app.get("/health")
async def health():
    return {"status": "ok akriti"} 