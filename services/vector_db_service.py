"""
Vector database service using Qdrant.
Stores incident history for semantic pre-analysis.
"""

import uuid
from datetime import datetime
from typing import List, Optional

from qdrant_client import QdrantClient
from qdrant_client.http import models
from qdrant_client.http.exceptions import UnexpectedResponse

from config import settings, get_embeddings


class VectorDBService:
    """Manages incident vector database in Qdrant."""
    
    def __init__(self):
        self._client: Optional[QdrantClient] = None
        self._embeddings = None
        self._connected = False
        self._collection_name = settings.qdrant_collection
    
    def connect(self) -> bool:
        """Connects to Qdrant and initializes embeddings."""
        try:
            # Connect to Qdrant
            self._client = QdrantClient(url=settings.qdrant_url)
            
            # Verify connection
            self._client.get_collections()
            
            # Initialize embeddings (demo uses lightweight deterministic embeddings)
            if settings.demo_mode:
                self._embeddings = self._get_demo_embeddings()
            else:
                self._embeddings = get_embeddings()
            
            # Create collection if not exists
            self._ensure_collection()
            
            self._connected = True
            return True
            
        except Exception as e:
            print(f"⚠️  Qdrant unavailable: {e}")
            self._connected = False
            return False

    def _get_demo_embeddings(self):
        """
        Lightweight deterministic embeddings for demo mode.
        Avoids downloading real models while keeping vector flow active.
        """
        import hashlib
        import math
        
        class _DemoEmbedder:
            size = 384
            
            def embed_query(self, text: str):
                # Hash the text to generate a reproducible pseudo-vector
                h = hashlib.sha256(text.encode("utf-8")).digest()
                # Repeat the hash to fill the required dimension
                raw = (h * ((self.size // len(h)) + 1))[: self.size]
                # Convert bytes to floats in range [0,1]
                return [b / 255.0 for b in raw]
        
        return _DemoEmbedder()
    
    @property
    def is_connected(self) -> bool:
        return self._connected and self._client is not None
    
    def _ensure_collection(self):
        """Creates collection if not exists."""
        try:
            self._client.get_collection(self._collection_name)
        except (UnexpectedResponse, Exception):
            # Collection doesn't exist, create it
            # all-MiniLM-L6-v2 dimension is 384
            self._client.create_collection(
                collection_name=self._collection_name,
                vectors_config=models.VectorParams(
                    size=384,
                    distance=models.Distance.COSINE
                )
            )
    
    def add_incident(self, incident: dict) -> Optional[str]:
        """
        Adds an incident to vector database.
        
        Args:
            incident: Dict with fields:
                - title: str
                - description: str
                - service: str
                - root_cause: str
                - resolution: str
                - date: str (ISO format)
                - resolution_time_minutes: int
        
        Returns:
            Created incident ID or None if failed
        """
        if not self.is_connected:
            return None
        
        try:
            # Generate unique ID
            incident_id = str(uuid.uuid4())
            
            # Create text for embedding
            text_for_embedding = f"""
            {incident.get('title', '')}
            {incident.get('description', '')}
            Service: {incident.get('service', '')}
            Cause: {incident.get('root_cause', '')}
            """
            
            # Generate embedding
            vector = self._embeddings.embed_query(text_for_embedding)
            
            # Add to Qdrant
            self._client.upsert(
                collection_name=self._collection_name,
                points=[
                    models.PointStruct(
                        id=incident_id,
                        vector=vector,
                        payload={
                            **incident,
                            "indexed_at": datetime.now().isoformat()
                        }
                    )
                ]
            )
            
            return incident_id
            
        except Exception as e:
            print(f"Error adding incident: {e}")
            return None
    
    def search_similar(self, query: str, limit: int = 5) -> List[dict]:
        """
        Searches for similar incidents by semantics.
        
        Args:
            query: Current problem description
            limit: Maximum number of results
        
        Returns:
            List of similar incidents with score
        """
        if not self.is_connected:
            return []
        
        try:
            # Generate query embedding
            vector = self._embeddings.embed_query(query)
            
            # Search similar
            results = self._client.search(
                collection_name=self._collection_name,
                query_vector=vector,
                limit=limit,
                score_threshold=0.5  # Minimum similarity
            )
            
            # Format results
            incidents = []
            for result in results:
                incident = result.payload.copy()
                incident["similarity_score"] = result.score
                incident["id"] = result.id
                incidents.append(incident)
            
            return incidents
            
        except Exception as e:
            print(f"Search error: {e}")
            return []
    
    def get_incident(self, incident_id: str) -> Optional[dict]:
        """Gets incident by ID."""
        if not self.is_connected:
            return None
        
        try:
            results = self._client.retrieve(
                collection_name=self._collection_name,
                ids=[incident_id]
            )
            
            if results:
                return results[0].payload
            return None
            
        except Exception:
            return None
    
    def delete_incident(self, incident_id: str) -> bool:
        """Removes incident by ID."""
        if not self.is_connected:
            return False
        
        try:
            self._client.delete(
                collection_name=self._collection_name,
                points_selector=models.PointIdsList(
                    points=[incident_id]
                )
            )
            return True
        except Exception:
            return False
    
    def get_stats(self) -> dict:
        """Returns collection statistics."""
        if not self.is_connected:
            return {"status": "disconnected"}
        
        try:
            info = self._client.get_collection(self._collection_name)
            
            return {
                "status": "connected",
                "collection": self._collection_name,
                "total_incidents": info.points_count,
                "vectors_size": info.config.params.vectors.size
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
    
    def seed_mock_incidents(self):
        """
        Populates database with mock incidents for demonstration.
        """
        mock_incidents = [
            {
                "title": "Throughput drop after deploy",
                "description": "Throughput dropped 40% after payment-confirmation-service deploy",
                "service": "payment-confirmation-service",
                "root_cause": "N+1 query introduced in new OrderRepository code",
                "resolution": "Rollback to previous version + fix query with optimized JOIN",
                "date": "2025-10-15",
                "resolution_time_minutes": 45
            },
            {
                "title": "Partner integration timeout",
                "description": "15% timeout rate on external partner API calls",
                "service": "order-processing-api",
                "root_cause": "Partner instability during high demand period",
                "resolution": "Increase timeout + circuit breaker + wait for normalization",
                "date": "2025-09-22",
                "resolution_time_minutes": 120
            },
            {
                "title": "High cluster latency",
                "description": "P99 latency rose to 2s across multiple k8s-prod-01 cluster services",
                "service": "multiple",
                "root_cause": "Node with disk issue causing etcd slowdown",
                "resolution": "Drain problematic node + replacement",
                "date": "2025-08-10",
                "resolution_time_minutes": 30
            },
            {
                "title": "OOMKilled in processing pods",
                "description": "Transaction-processor pods restarting due to OOMKilled",
                "service": "transaction-processor",
                "root_cause": "Memory leak in large batch processing",
                "resolution": "Increase memory limit + fix code to process in chunks",
                "date": "2025-07-05",
                "resolution_time_minutes": 60
            },
            {
                "title": "SSL certificate error with partner",
                "description": "All calls to external partner failing - SSL handshake failed",
                "service": "partner-integration-service",
                "root_cause": "Partner certificate expired",
                "resolution": "Contact partner for renewal + temporary workaround",
                "date": "2025-06-18",
                "resolution_time_minutes": 180
            }
        ]
        
        added = 0
        for incident in mock_incidents:
            if self.add_incident(incident):
                added += 1
        
        return added


# Global instance
vector_db_service = VectorDBService()
