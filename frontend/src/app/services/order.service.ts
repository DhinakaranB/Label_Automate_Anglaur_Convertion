import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

@Injectable({
  providedIn: 'root'
})
export class OrderService {
  private apiUrl = environment.apiUrl;

  constructor(private http: HttpClient) { }

  getOrderList(tab: string, page: number, search?: string): Observable<any> {
    let params = new HttpParams()
      .set('tab', tab)
      .set('page', page.toString());
    
    if (search) {
      params = params.set('search', search);
    }

    return this.http.get(`${this.apiUrl}/Orderlist`, { params });
  }

  uploadOrder(file: File): Observable<any> {
    const formData = new FormData();
    formData.append('orderFile', file);
    return this.http.post(`${this.apiUrl}/saveOrder`, formData);
  }

  approveOrder(orderId: string): Observable<any> {
    return this.http.post(`${this.apiUrl}/approve_order`, { order_id: orderId });
  }

  rejectOrder(orderId: string, reason: string): Observable<any> {
    return this.http.post(`${this.apiUrl}/reject_order`, { order_id: orderId, reason });
  }

  downloadPdf(orderId: string): Observable<Blob> {
    return this.http.get(`${this.apiUrl}/download-all-pdfs/${orderId}`, { responseType: 'blob' });
  }

  sendMail(orderId: string): Observable<any> {
    return this.http.get(`${this.apiUrl}/send_mail/${orderId}`);
  }

  getDashboardSummary(): Observable<any> {
    return this.http.get(`${this.apiUrl}/dashboard`);
  }
}
