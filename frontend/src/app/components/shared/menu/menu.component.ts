import { Component } from '@angular/core';

@Component({
  selector: 'app-menu',
  templateUrl: './menu.component.html',
  styleUrls: ['./menu.component.css']
})
export class MenuComponent {
  menuItems = [
    { label: 'Dashboard', route: '/dashboard', icon: 'fa-dashboard' },
    { label: 'Order List', route: '/orders', icon: 'fa-list' },
    { label: 'Order Uploader', route: '/order-uploader', icon: 'fa-upload' },
    { label: 'Live Status', route: '/live-status', icon: 'fa-signal' }
  ];
}
