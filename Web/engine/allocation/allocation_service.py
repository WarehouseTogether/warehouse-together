"""
AllocationService - High-level allocation operations
"""
from typing import Dict, Optional
from Web.database import db
from Web.models import AllocationQueue, QueueStatus
from .allocate_orders import allocate_orders


class AllocationService:
    """Service for managing order allocations"""
    
    @staticmethod
    def queue_order_for_allocation(
        order_id: str,
        allocation_type: str = "PICK",
        priority: int = 30,
        allocation_template_id: Optional[int] = None,
    ) -> Dict:
        """Queue all orderlines of an order for allocation processing
        
        Args:
            order_id: Order to queue for allocation
            allocation_type: Allocation strategy (PICK, REPLENISH, etc.)
            priority: Queue priority (lower = higher priority)
            allocation_template_id: Optional engine allocation template id to stamp onto queue rows
            
        Returns:
            Dict with queue statistics
        """
        from .requests import queue_orders

        result = queue_orders([order_id], priority=priority,
                              allocation_type=allocation_type,
                              allocation_template_id=allocation_template_id)
        db.session.commit()
        queued_count = result["newly_queued"]
        return {
            "order_id": order_id,
            "orderlines_total": result["total_orderlines"],
            "orderlines_queued": queued_count,
            "message": f"Queued {queued_count} allocation requests",
        }

    @staticmethod
    def process_allocation_queue(
        batch_size: int = 100,
        allocation_type: Optional[str] = None,
        allocation_template_id: Optional[int] = None,
    ) -> Dict:
        """Process pending allocation queue entries
        
        Returns:
            Processing report from allocate_orders function
        """
        return allocate_orders(
            batch_size=batch_size,
            allocation_type=allocation_type,
            allocation_template_id=allocation_template_id,
        )
    
    @staticmethod
    def get_allocation_queue_status() -> Dict:
        """Get current allocation queue statistics
        
        Returns:
            Dict with queue counts by status
        """
        from sqlalchemy import func
        
        stats = db.session.query(
            AllocationQueue.status,
            func.count(AllocationQueue.id).label('count')
        ).group_by(AllocationQueue.status).all()
        
        result = {status.value: 0 for status in QueueStatus}
        for status, count in stats:
            result[status.value] = count
            
        result['total'] = sum(result.values())
        return result
