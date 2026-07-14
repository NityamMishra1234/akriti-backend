"""MongoDB connection (motor = async pymongo)."""
import certifi
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase  
from app.core.config import settings

client: AsyncIOMotorClient | None = None


async def connect() -> None:
    global client
    client = AsyncIOMotorClient(
        settings.mongo_uri,
        tlsCAFile=certifi.where(),        
        serverSelectionTimeoutMS=10000,   
    )
    await client.admin.command("ping")    
    await client[settings.mongo_db_name].users.create_index("email", unique=True)


async def close() -> None:
    if client:
        client.close()


def get_db() -> AsyncIOMotorDatabase:
    assert client is not None, "Mongo not connected. Did startup run?"
    return client[settings.mongo_db_name]