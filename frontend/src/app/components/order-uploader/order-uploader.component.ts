import { Component } from '@angular/core';
import { Router } from '@angular/router';
import { OrderService } from '../../services/order.service';

@Component({
  selector: 'app-order-uploader',
  templateUrl: './order-uploader.component.html',
  styleUrls: ['./order-uploader.component.css']
})
export class OrderUploaderComponent {
  selectedFiles: File[] = [];
  uploading = false;

  constructor(
    private orderService: OrderService,
    private router: Router
  ) { }

  onFileSelect(event: any) {
    this.selectedFiles = Array.from(event.target.files);
  }

  uploadFiles() {
    if (this.selectedFiles.length === 0) {
      alert('Please select files to upload');
      return;
    }

    this.uploading = true;
    const uploadPromises = this.selectedFiles.map(file => 
      this.orderService.uploadOrder(file).toPromise()
    );

    Promise.all(uploadPromises).then(() => {
      alert('Files uploaded successfully');
      this.router.navigate(['/live-status']);
    }).catch(error => {
      alert('Upload failed');
      this.uploading = false;
    });
  }
}
