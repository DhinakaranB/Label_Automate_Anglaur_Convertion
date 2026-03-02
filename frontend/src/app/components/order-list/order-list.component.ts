import { Component, OnInit } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { OrderService } from '../../services/order.service';

@Component({
  selector: 'app-order-list',
  templateUrl: './order-list.component.html',
  styleUrls: ['./order-list.component.css']
})
export class OrderListComponent implements OnInit {
  orders: any[] = [];
  activeTab = 'pending';
  page = 1;
  totalPages = 1;
  search = '';
  loading = false;

  constructor(
    private orderService: OrderService,
    private route: ActivatedRoute,
    private router: Router
  ) { }

  ngOnInit() {
    this.route.queryParams.subscribe(params => {
      this.activeTab = params['tab'] || 'pending';
      this.page = +params['page'] || 1;
      this.search = params['search'] || '';
      this.loadOrders();
    });
  }

  loadOrders() {
    this.loading = true;
    this.orderService.getOrderList(this.activeTab, this.page, this.search).subscribe({
      next: (data) => {
        this.orders = data.orders || [];
        this.totalPages = data.total_pages || 1;
        this.loading = false;
      },
      error: (error) => {
        console.error('Error loading orders:', error);
        this.loading = false;
      }
    });
  }

  changeTab(tab: string) {
    this.router.navigate(['/orders'], { queryParams: { tab, page: 1 } });
  }

  changePage(page: number) {
    this.router.navigate(['/orders'], { queryParams: { tab: this.activeTab, page } });
  }

  approveOrder(orderId: string) {
    if (confirm('Are you sure you want to approve this order?')) {
      this.orderService.approveOrder(orderId).subscribe({
        next: () => {
          alert('Order approved successfully');
          this.loadOrders();
        },
        error: (error) => alert('Failed to approve order')
      });
    }
  }

  rejectOrder(orderId: string) {
    const reason = prompt('Enter rejection reason:');
    if (reason) {
      this.orderService.rejectOrder(orderId, reason).subscribe({
        next: () => {
          alert('Order rejected successfully');
          this.loadOrders();
        },
        error: (error) => alert('Failed to reject order')
      });
    }
  }

  downloadPdf(orderId: string) {
    this.orderService.downloadPdf(orderId).subscribe({
      next: (blob) => {
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${orderId}_pdfs.zip`;
        a.click();
      },
      error: (error) => alert('Failed to download PDF')
    });
  }

  sendMail(orderId: string) {
    this.orderService.sendMail(orderId).subscribe({
      next: (response) => {
        alert(response.status ? 'Mail sent successfully' : 'Mail failed');
      },
      error: (error) => alert('Failed to send mail')
    });
  }
}
