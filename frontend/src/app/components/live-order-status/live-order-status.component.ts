import { Component } from '@angular/core';

@Component({
  selector: 'app-live-order-status',
  templateUrl: './live-order-status.component.html',
  styleUrls: ['./live-order-status.component.css']
})
export class LiveOrderStatusComponent {
  liveOrders: any[] = [];
}
