"""
Deploy providers implementations.
Supports GitHub, GitLab, ArgoCD, and Mock.
"""

import requests
from datetime import datetime, timedelta
from typing import Dict, Optional

from providers.base_provider import BaseDeployProvider
from integrations_config import integrations


class GitHubDeployProvider(BaseDeployProvider):
    """GitHub deploy provider implementation."""
    
    def __init__(self):
        self.config = integrations.github
        self.base_url = "https://api.github.com"
        self.headers = {
            "Authorization": f"Bearer {self.config.token}",
            "Accept": "application/vnd.github.v3+json"
        }
    
    def get_recent_deploys(
        self, 
        service: str, 
        hours_window: int = 4
    ) -> Dict:
        """Gets recent deploys from GitHub deployments API."""
        
        try:
            # Get deployments
            response = requests.get(
                f"{self.base_url}/repos/{self.config.org}/{service}/deployments",
                headers=self.headers,
                params={"per_page": 10},
                timeout=30
            )
            response.raise_for_status()
            deployments = response.json()
            
            cutoff = datetime.now() - timedelta(hours=hours_window)
            
            deploys = []
            for dep in deployments:
                created = datetime.fromisoformat(dep["created_at"].replace("Z", "+00:00"))
                if created.replace(tzinfo=None) >= cutoff:
                    deploys.append({
                        "timestamp": dep["created_at"],
                        "version": dep.get("ref", "unknown"),
                        "author": dep.get("creator", {}).get("login", "unknown"),
                        "environment": dep.get("environment", "production"),
                        "status": dep.get("task", "deploy")
                    })
            
            return {
                "service": service,
                "hours_window": hours_window,
                "source": "github",
                "total_deploys": len(deploys),
                "deploys": deploys
            }
            
        except Exception as e:
            return {
                "service": service,
                "error": str(e),
                "source": "github"
            }
    
    def get_commit_details(
        self, 
        version: str, 
        service: str = ""
    ) -> Dict:
        """Gets commit details from GitHub."""
        
        try:
            # Get commit info
            response = requests.get(
                f"{self.base_url}/repos/{self.config.org}/{service}/commits/{version}",
                headers=self.headers,
                timeout=30
            )
            response.raise_for_status()
            commit = response.json()
            
            return {
                "version": version,
                "service": service,
                "source": "github",
                "author": commit.get("commit", {}).get("author", {}).get("name", "unknown"),
                "message": commit.get("commit", {}).get("message", ""),
                "timestamp": commit.get("commit", {}).get("author", {}).get("date", ""),
                "diff_summary": {
                    "files_modified": len(commit.get("files", [])),
                    "lines_added": sum(f.get("additions", 0) for f in commit.get("files", [])),
                    "lines_removed": sum(f.get("deletions", 0) for f in commit.get("files", []))
                },
                "files": [
                    {
                        "path": f.get("filename", ""),
                        "changes": f.get("patch", "")[:200] if f.get("patch") else ""
                    }
                    for f in commit.get("files", [])[:10]
                ]
            }
            
        except Exception as e:
            return {
                "version": version,
                "service": service,
                "error": str(e),
                "source": "github"
            }


class ArgoCDDeployProvider(BaseDeployProvider):
    """ArgoCD deploy provider implementation."""
    
    def __init__(self):
        self.config = integrations.argo
        self.base_url = self.config.url
        self.headers = {
            "Authorization": f"Bearer {self.config.token}",
            "Content-Type": "application/json"
        }
    
    def get_recent_deploys(
        self, 
        service: str, 
        hours_window: int = 4
    ) -> Dict:
        """Gets recent deploys from ArgoCD."""
        
        try:
            # Get application history
            response = requests.get(
                f"{self.base_url}/api/v1/applications/{service}",
                headers=self.headers,
                timeout=30
            )
            response.raise_for_status()
            app = response.json()
            
            history = app.get("status", {}).get("history", [])
            cutoff = datetime.now() - timedelta(hours=hours_window)
            
            deploys = []
            for entry in history:
                deployed = datetime.fromisoformat(entry.get("deployedAt", "").replace("Z", "+00:00"))
                if deployed.replace(tzinfo=None) >= cutoff:
                    deploys.append({
                        "timestamp": entry.get("deployedAt"),
                        "version": entry.get("revision", "unknown"),
                        "source": entry.get("source", {}),
                        "status": "deployed"
                    })
            
            return {
                "service": service,
                "hours_window": hours_window,
                "source": "argocd",
                "total_deploys": len(deploys),
                "deploys": deploys
            }
            
        except Exception as e:
            return {
                "service": service,
                "error": str(e),
                "source": "argocd"
            }
    
    def get_commit_details(
        self, 
        version: str, 
        service: str = ""
    ) -> Dict:
        """Gets revision details from ArgoCD."""
        
        try:
            response = requests.get(
                f"{self.base_url}/api/v1/applications/{service}/revisions/{version}/metadata",
                headers=self.headers,
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return {
                "version": version,
                "service": service,
                "source": "argocd",
                "author": data.get("author", "unknown"),
                "message": data.get("message", ""),
                "timestamp": data.get("date", "")
            }
            
        except Exception as e:
            return {
                "version": version,
                "service": service,
                "error": str(e),
                "source": "argocd"
            }


class MockDeployProvider(BaseDeployProvider):
    """Mock deploy provider for demo mode."""
    
    def get_recent_deploys(
        self, 
        service: str, 
        hours_window: int = 4
    ) -> Dict:
        now = datetime.now()
        return {
            "service": service,
            "hours_window": hours_window,
            "source": "mock",
            "total_deploys": 2,
            "deploys": [
                {
                    "timestamp": (now - timedelta(minutes=17)).isoformat(),
                    "version": "2.4.1",
                    "previous_version": "2.4.0",
                    "author": "dev.carlos",
                    "changeset": "fix: order confirmation query adjustment",
                    "changed_files": [
                        "src/services/ConfirmationService.java",
                        "src/repositories/OrderRepository.java"
                    ],
                    "status": "deployed"
                },
                {
                    "timestamp": (now - timedelta(hours=6)).isoformat(),
                    "version": "2.4.0",
                    "previous_version": "2.3.9",
                    "author": "dev.ana",
                    "changeset": "feat: new health check endpoint",
                    "changed_files": ["src/controllers/HealthController.java"],
                    "status": "deployed"
                }
            ]
        }
    
    def get_commit_details(
        self, 
        version: str, 
        service: str = ""
    ) -> Dict:
        return {
            "version": version,
            "service": service,
            "source": "mock",
            "author": "dev.carlos",
            "message": "fix: order confirmation query adjustment",
            "diff_summary": {
                "files_modified": 3,
                "lines_added": 127,
                "lines_removed": 45
            },
            "files": [
                {
                    "path": "src/services/ConfirmationService.java",
                    "changes": "Change in pending transactions query"
                },
                {
                    "path": "src/repositories/OrderRepository.java",
                    "changes": "Added JOIN with partners table"
                }
            ],
            "tests": {
                "executed": 145,
                "passed": 145,
                "failed": 0
            }
        }


def get_deploy_provider() -> BaseDeployProvider:
    """
    Factory function that returns the appropriate deploy provider
    based on integrations_config.
    """
    if integrations.argo.enabled:
        return ArgoCDDeployProvider()
    
    if integrations.github.enabled:
        return GitHubDeployProvider()
    
    if integrations.gitlab.enabled:
        # GitLabDeployProvider would go here
        pass
    
    return MockDeployProvider()
