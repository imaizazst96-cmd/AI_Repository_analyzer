"""Optional MongoDB Atlas memory: opt-in, namespaced, no chat or credentials stored."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from pymongo import MongoClient
from pymongo.errors import PyMongoError


class MemoryError(Exception):
    """Safe user-facing database error."""


class MemoryStore:
    def __init__(self, uri: str, profile_key: str):
        if not uri.startswith(("mongodb+srv://", "mongodb://")):
            raise MemoryError("Enter a valid MongoDB connection URI.")
        if len(profile_key.strip()) < 20:
            raise MemoryError("Use a private, random memory profile key of at least 20 characters.")
        # A profile key is a private namespace, not full user authentication.
        self.profile_id = hashlib.sha256(profile_key.encode("utf-8")).hexdigest()
        try:
            self.client = MongoClient(
                uri, serverSelectionTimeoutMS=4500, connectTimeoutMS=4500,
                socketTimeoutMS=5000, timeoutMS=6500, appname="RepoPilotAI",
            )
            self.client.admin.command("ping")
            self.collection = self.client["repopilot_ai"]["profiles"]
        except (PyMongoError, ValueError):
            raise MemoryError("MongoDB connection failed. Verify the URI, Atlas database user and network access.") from None

    def close(self):
        self.client.close()

    def load(self) -> dict:
        try:
            doc = self.collection.find_one({"_id": self.profile_id}, {"_id": 0}) or {}
            return {"preferences": str(doc.get("preferences", ""))[:800], "repositories": list(doc.get("repositories", []))[:20]}
        except PyMongoError:
            raise MemoryError("Long-term memory could not be read. Session memory is still available.") from None

    def save_preferences(self, preferences: str):
        try:
            self.collection.update_one(
                {"_id": self.profile_id},
                {"$set": {"preferences": preferences[:800], "updated_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
        except PyMongoError:
            raise MemoryError("Preferences could not be saved to MongoDB.") from None

    def remember_repository(self, info: dict):
        entry = {"name": info["full_name"], "url": info["url"], "analyzed_at": datetime.now(timezone.utc)}
        try:
            # Deduplicate by repo name; keep only the 20 most recent entries.
            self.collection.update_one(
                {"_id": self.profile_id}, {"$pull": {"repositories": {"name": entry["name"]}}}, upsert=True,
            )
            self.collection.update_one(
                {"_id": self.profile_id},
                {"$push": {"repositories": {"$each": [entry], "$position": 0, "$slice": 20}},
                 "$set": {"updated_at": datetime.now(timezone.utc)}}, upsert=True,
            )
        except PyMongoError:
            raise MemoryError("Repository history could not be saved to MongoDB.") from None
