"""Filesystem watcher entry point reserved for local notice-drop integration.

Notice ingestion currently enters through the authenticated document upload API
and RQ worker; this module provides the documented integration seam.
"""
