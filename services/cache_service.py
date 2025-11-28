"""
Cache service using Redis.
Caches metrics, deploys and other data to reduce API calls and costs.
"""

import json
import hashlib
from datetime import datetime
from typing import Any, Optional

import redis

from config import settings


class CacheService:
    """Manages data cache in Redis."""
    
    def __init__(self):
        self._client: Optional[redis.Redis] = None
        self._connected = False
    
    def connect(self) -> bool:
        """Connects to Redis."""
        try:
            self._client = redis.from_url(
                settings.redis_url,
                decode_responses=True
            )
            self._client.ping()
            self._connected = True
            return True
        except Exception as e:
            print(f"⚠️  Redis unavailable: {e}")
            self._connected = False
            return False
    
    @property
    def is_connected(self) -> bool:
        return self._connected and self._client is not None
    
    def _make_key(self, prefix: str, params: dict) -> str:
        """Generates unique key based on parameters."""
        params_str = json.dumps(params, sort_keys=True)
        hash_str = hashlib.md5(params_str.encode()).hexdigest()[:12]
        return f"anomaly:{prefix}:{hash_str}"
    
    def get(self, prefix: str, params: dict) -> Optional[dict]:
        """Gets value from cache."""
        if not self.is_connected:
            return None
        
        try:
            key = self._make_key(prefix, params)
            value = self._client.get(key)
            
            if value:
                data = json.loads(value)
                return data.get("value")
            
            return None
        except Exception:
            return None
    
    def set(self, prefix: str, params: dict, value: Any, ttl: int = None) -> bool:
        """Saves value to cache."""
        if not self.is_connected:
            return False
        
        try:
            key = self._make_key(prefix, params)
            data = {
                "value": value,
                "cached_at": datetime.now().isoformat()
            }
            
            ttl = ttl or settings.cache_ttl_seconds
            self._client.setex(key, ttl, json.dumps(data))
            return True
        except Exception:
            return False
    
    def get_or_fetch(self, prefix: str, params: dict, fetch_fn, ttl: int = None) -> Any:
        """
        Gets from cache or executes function to fetch data.
        Cache-aside pattern.
        """
        # Try to get from cache
        cached = self.get(prefix, params)
        if cached is not None:
            return cached, True  # Returns data and cache hit flag
        
        # Not found, execute function
        value = fetch_fn()
        
        # Save to cache
        self.set(prefix, params, value, ttl)
        
        return value, False  # Returns data and cache miss flag
    
    def invalidate(self, prefix: str, params: dict) -> bool:
        """Removes entry from cache."""
        if not self.is_connected:
            return False
        
        try:
            key = self._make_key(prefix, params)
            self._client.delete(key)
            return True
        except Exception:
            return False
    
    def clear_all(self, prefix: str = None) -> int:
        """Clears all entries (optionally by prefix)."""
        if not self.is_connected:
            return 0
        
        try:
            pattern = f"anomaly:{prefix}:*" if prefix else "anomaly:*"
            keys = self._client.keys(pattern)
            
            if keys:
                return self._client.delete(*keys)
            return 0
        except Exception:
            return 0
    
    def get_stats(self) -> dict:
        """Returns cache statistics."""
        if not self.is_connected:
            return {"status": "disconnected"}
        
        try:
            info = self._client.info("stats")
            keys = self._client.keys("anomaly:*")
            
            return {
                "status": "connected",
                "total_keys": len(keys),
                "hits": info.get("keyspace_hits", 0),
                "misses": info.get("keyspace_misses", 0)
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}


# Global instance
cache_service = CacheService()
