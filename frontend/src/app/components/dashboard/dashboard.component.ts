import { Component, OnInit } from '@angular/core';
import { OrderService } from '../../services/order.service';

@Component({
  selector: 'app-dashboard',
  templateUrl: './dashboard.component.html',
  styleUrls: ['./dashboard.component.css']
})
export class DashboardComponent implements OnInit {
  orderSummary: any = {};

  constructor(private orderService: OrderService) { }

  ngOnInit() {
    this.loadDashboard();
  }

  loadDashboard() {
    this.orderService.getDashboardSummary().subscribe({
      next: (data) => {
        this.orderSummary = data.orderSummary || {};
      },
      error: (error) => console.error('Error loading dashboard:', error)
    });
  }

  getArrowIcon(current: number, previous: number): string {
    if (current > previous) return 'fa-arrow-up';
    if (current < previous) return 'fa-arrow-down';
    return 'fa-minus';
  }
}
