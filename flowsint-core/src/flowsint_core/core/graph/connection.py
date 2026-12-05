"""
Neo4j connection management.

This module provides a singleton connection manager for Neo4j with proper
connection pooling and transaction management.
"""

import os
import re
from threading import Lock
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from neo4j import Driver, GraphDatabase, ManagedTransaction

load_dotenv()

# Dynamic labels ($(...)) used by the repository need Neo4j 5.26.
MIN_NEO4J_VERSION = (5, 26)


class Neo4jConnection:
    """
    Singleton Neo4j connection manager with proper connection pooling.

    This class implements the Singleton pattern to ensure only one Neo4j driver
    instance exists throughout the application lifecycle, providing efficient
    connection pooling and resource management.
    """

    _instance: Optional["Neo4jConnection"] = None
    _lock: Lock = Lock()
    _driver: Optional[Driver] = None
    _server_checked: bool = False

    def __new__(
        cls,
        uri: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> "Neo4jConnection":
        """
        Create or return the singleton instance.

        Thread-safe singleton implementation using double-checked locking.
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    instance = super().__new__(cls)
                    cls._instance = instance
        return cls._instance

    def __init__(
        self,
        uri: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> None:
        """
        Initialize the Neo4j connection (only once).

        Args:
            uri: Neo4j connection URI
            user: Neo4j username
            password: Neo4j password
        """
        # Only initialize once
        if self._driver is None:
            resolved_uri = uri or os.getenv("NEO4J_URI_BOLT")
            resolved_user = user or os.getenv("NEO4J_USERNAME")
            resolved_password = password or os.getenv("NEO4J_PASSWORD")

            if not resolved_uri or not resolved_user or not resolved_password:
                raise ValueError("Neo4j connection credentials are required")

            self._uri = resolved_uri
            self._user = resolved_user
            self._password = resolved_password

            self._driver = GraphDatabase.driver(
                self._uri,
                auth=(self._user, self._password),
                max_connection_pool_size=50,
                connection_acquisition_timeout=60.0,
            )

    @classmethod
    def get_instance(cls) -> "Neo4jConnection":
        """
        Get the singleton instance.

        Returns:
            The singleton Neo4jConnection instance
        """
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def get_driver(self) -> Driver:
        """
        Get the Neo4j driver instance.

        Returns:
            Neo4j Driver instance
        """
        if not self._server_checked:
            self._require_supported_server()
        return self._open_driver()

    def _open_driver(self) -> Driver:
        if self._driver is None:
            raise RuntimeError("The Neo4j connection is closed")
        return self._driver

    def _require_supported_server(self) -> None:
        with self._open_driver().session() as session:
            record = session.run(
                "CALL dbms.components() YIELD versions RETURN versions[0] AS version"
            ).single(strict=True)
        version = record["version"]
        if tuple(int(n) for n in re.findall(r"\d+", version)[:2]) < MIN_NEO4J_VERSION:
            raise RuntimeError(
                f"Flowsint needs Neo4j 5.26 or later, but the server runs {version}. "
                "Upgrade Neo4j (with the bundled compose files: docker compose pull)."
            )
        self._server_checked = True

    def query(
        self, query: str, parameters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Execute a single query.

        Args:
            query: Cypher query string
            parameters: Query parameters

        Returns:
            List of result records as dictionaries
        """
        with self.get_driver().session() as session:
            cleaned_params = self._clean_parameters(parameters)
            result = session.run(query, cleaned_params)
            return result.data()

    @staticmethod
    def _clean_parameters(parameters: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Remove None keys from parameters dict to avoid Neo4j errors."""
        if not parameters:
            return {}
        return {k: v for k, v in parameters.items() if k is not None}

    def execute_write(
        self, query: str, parameters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Execute a write query within a write transaction.

        Args:
            query: Cypher query string
            parameters: Query parameters

        Returns:
            List of result records as dictionaries
        """

        def _execute(tx: ManagedTransaction) -> List[Dict[str, Any]]:
            cleaned_params = self._clean_parameters(parameters)
            result = tx.run(query, cleaned_params)
            return result.data()

        with self.get_driver().session() as session:
            return session.execute_write(_execute)

    def execute_batch(
        self, queries: List[tuple[str, Dict[str, Any]]]
    ) -> List[List[Dict[str, Any]]]:
        """
        Execute multiple queries in a single transaction.

        Args:
            queries: List of (query, parameters) tuples

        Returns:
            List of results, one for each query
        """

        def _execute_batch(tx: ManagedTransaction) -> List[List[Dict[str, Any]]]:
            results = []
            for query, params in queries:
                cleaned_params = self._clean_parameters(params)
                result = tx.run(query, cleaned_params)
                results.append(result.data())
            return results

        with self.get_driver().session() as session:
            return session.execute_write(_execute_batch)

    def close(self) -> None:
        """Close the driver connection."""
        if self._driver:
            self._driver.close()
            self._driver = None

    def verify_connectivity(self) -> bool:
        """
        Verify the connection to Neo4j.

        Returns:
            True if connection is successful, False otherwise
        """
        try:
            with self._open_driver().session() as session:
                result = session.run("RETURN 1")
                return bool(result.single(strict=True)[0] == 1)
        except Exception:
            return False

    @classmethod
    def reset_instance(cls) -> None:
        """
        Reset the singleton instance (mainly for testing).

        WARNING: This should only be used in test scenarios.
        """
        with cls._lock:
            if cls._instance and cls._instance._driver:
                cls._instance._driver.close()
            cls._instance = None
            cls._driver = None


# Create the default singleton instance
try:
    URI = os.getenv("NEO4J_URI_BOLT")
    USERNAME = os.getenv("NEO4J_USERNAME")
    PASSWORD = os.getenv("NEO4J_PASSWORD")

    neo4j_connection: Optional[Neo4jConnection]
    if URI and USERNAME and PASSWORD:
        neo4j_connection = Neo4jConnection(URI, USERNAME, PASSWORD)
    else:
        # Don't create instance if credentials are missing
        neo4j_connection = None
except Exception as e:
    import logging

    logging.getLogger(__name__).warning(f"Failed to initialize Neo4j connection: {e}")
    neo4j_connection = None
