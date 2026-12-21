"""Local Mock TMS service.

IMPORTANT: This service simulates ONLY the operational constraints confirmed in the
Dellivery challenge pack (50/page pagination, 30 req/min rate limit, intermittent 500s,
pincode serviceability check, Idempotency-Key enforcement, and lost-response faults).
Its URL paths (/mock/v1/...) and schemas are NOT the unverified production TMS contract.
"""
