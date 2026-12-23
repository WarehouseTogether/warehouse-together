"""Allocation statuses: the single source for every module and query.

ALLOCATED  reserved, stock still where it was reserved; may be taken back.
COMMITTED  picked or packed; belongs to its order until shipped.
RELEASED   given up, its order line queued for allocation again.
CANCELLED  given up, not to be reallocated.

Both ACTIVE statuses hold stock: free stock excludes them.
"""

ALLOCATED_STATUS = "ALLOCATED"
COMMITTED_STATUS = "COMMITTED"
RELEASED_STATUS = "RELEASED"
CANCELLED_STATUS = "CANCELLED"
ACTIVE_ALLOCATION_STATUSES = (ALLOCATED_STATUS, COMMITTED_STATUS)
