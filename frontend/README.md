# Label Automation - Angular Frontend

## Setup Instructions

### 1. Install Dependencies
```bash
cd A:\Label_UI\frontend
npm install
```

### 2. Install Angular CLI (if not installed)
```bash
npm install -g @angular/cli
```

### 3. Run Development Server
```bash
ng serve
```
Application will run on: http://localhost:4200

### 4. Build for Production
```bash
ng build --configuration production
```

## Backend Setup (Flask)

### 1. Add CORS Support
Install flask-cors:
```bash
pip install flask-cors
```

### 2. Update app.py
Add CORS configuration:
```python
from flask_cors import CORS

app = Flask(__name__)
CORS(app, supports_credentials=True, origins=['http://localhost:4200'])
```

### 3. Modify Routes to Return JSON
Change all routes from:
```python
return render_template('dashboard.html', data=data)
```

To:
```python
return jsonify(data)
```

## Project Structure

```
frontend/
├── src/
│   ├── app/
│   │   ├── components/
│   │   │   ├── dashboard/
│   │   │   ├── login/
│   │   │   ├── order-list/
│   │   │   ├── order-uploader/
│   │   │   ├── live-order-status/
│   │   │   └── shared/
│   │   ├── services/
│   │   │   ├── auth.service.ts
│   │   │   └── order.service.ts
│   │   ├── guards/
│   │   │   └── auth.guard.ts
│   │   └── interceptors/
│   │       └── auth.interceptor.ts
│   ├── assets/
│   └── environments/
├── package.json
└── angular.json
```

## API Endpoints Required

- POST /login
- GET /logout
- GET /dashboard
- GET /Orderlist
- POST /saveOrder
- POST /approve_order
- POST /reject_order
- GET /download-all-pdfs/:orderId
- GET /send_mail/:orderId

## Next Steps

1. Move Python routes to `backend/` folder
2. Update all Flask routes to return JSON
3. Test API endpoints with Postman
4. Run Angular frontend
5. Connect frontend to backend APIs
