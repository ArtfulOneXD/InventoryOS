# Payment Setup

This branch adds Stripe and PayPal checkout support for the ecommerce storefront.

## Env File Format

Add the keys to your local `.env` file in standard dotenv format:

```env
KEY=value
```

Use plain values with no surrounding quotes unless your value actually needs them.

## Required Core Settings

These are already used by the app outside payments:

```env
SECRET_KEY=your-django-secret-key
DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/DB_NAME
ALLOWED_HOSTS=localhost,127.0.0.1
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_cloudinary_api_key
CLOUDINARY_API_SECRET=your_cloudinary_api_secret
```

## Required Stripe Keys

These are read from `config/settings/base.py` and used by the Stripe checkout flow:

```env
STRIPE_SECRET_KEY=sk_test_1234567890abcdef
STRIPE_PUBLISHABLE_KEY=pk_test_1234567890abcdef
STRIPE_WEBHOOK_SECRET=whsec_1234567890abcdef
```

Field details:

- `STRIPE_SECRET_KEY`
  Server-side Stripe API key. Must be a secret key. Test keys usually start with `sk_test_`.
- `STRIPE_PUBLISHABLE_KEY`
  Client-safe Stripe key. Test keys usually start with `pk_test_`.
- `STRIPE_WEBHOOK_SECRET`
  Signing secret for the Stripe webhook endpoint:
  `http://127.0.0.1:8001/api/stripe/webhook/`
  Values usually start with `whsec_`.

## Required PayPal Keys

These are used by the PayPal create-order and capture-order flow:

```env
PAYPAL_CLIENT_ID=your_paypal_sandbox_client_id
PAYPAL_CLIENT_SECRET=your_paypal_sandbox_client_secret
PAYPAL_BASE_URL=https://api-m.sandbox.paypal.com
```

Field details:

- `PAYPAL_CLIENT_ID`
  The PayPal app client ID used by the JS SDK in the browser.
- `PAYPAL_CLIENT_SECRET`
  The matching PayPal app secret used by the server.
- `PAYPAL_BASE_URL`
  For local and sandbox testing, use:
  `https://api-m.sandbox.paypal.com`
  For production later, use:
  `https://api-m.paypal.com`

## Local Testing Notes

- Stripe checkout needs valid Stripe test keys.
- Stripe payment confirmation also needs webhook forwarding to:
  `http://127.0.0.1:8001/api/stripe/webhook/`
- PayPal checkout needs sandbox app credentials.
- If these keys are missing, the checkout page will render but payment submission will show a configuration warning instead of completing payment.
