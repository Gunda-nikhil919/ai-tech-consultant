# Meeting B — E-commerce Workflow (checkout & payments)

Date: 2026-11-20
Client: Diego Ramirez, operations lead at FarmCart (farmers market directory + orders)
Attendees: Diego Ramirez (client), Alex (consultant)

Alex: Diego, thanks for the time. Today: checkout, order notifications, and payments.
Diego: Right. We sell produce boxes through the directory. Checkout abandonment is high.
Alex: What happens at checkout now?
Diego: Three steps. Members create an account before they can buy. Non-members bounce.
Alex: So guest checkout is the first fix?
Diego: Yes. Let people buy without an account, then offer account creation after payment.
Alex: Reasonable. Payment providers — who do you use?
Diego: Stripe today, but our retail partners want PayPal too.
Alex: Do your partners' requirements include anything specific, like split payouts?
Diego: Some markets want per-vendor payouts. That's phase two, not now.
Alex: Noted — split payouts excluded for now. What about order notifications?
Diego: Buyers get email. Vendors don't get anything. They miss orders.
Alex: Vendor notifications — email only, or SMS too?
Diego: Email first. SMS later if volume justifies it.
Alex: What triggers a vendor notification today?
Diego: Nothing. That's the problem. They should get one when an order includes their products.
Alex: And order statuses? Which ones exist?
Diego: Pending, paid, ready for pickup, completed, refunded.
Alex: Should vendors see status changes or just new orders?
Diego: New orders and refunds. Ready-for-pickup too, that's when they prep.
Alex: Fine. Where are orders stored?
Diego: In our admin, a simple table. It doesn't scale but works.
Alex: Any integration with inventory?
Diego: Manual. Vendors update stock themselves.
Alex: So this project is checkout UX, notifications, payments config — not inventory automation?
Diego: Correct.
Alex: Compliance — you're handling card data?
Diego: Stripe handles everything. We never see card numbers.
Alex: Good, that keeps scope tight. What about refunds? Who issues them?
Diego: I do, from the Stripe dashboard. The site should let admins refund too.
Alex: Refunds in the admin panel — that's a build item. Do you want full refund or partial?
Diego: Partial. A box might have one bad item.
Alex: Understood. Deadlines?
Diego: Our season starts April 1st. Live by March 15th.
Alex: And budget?
Diego: We have twenty thousand approved for this.
Alex: That's workable if we phase the PayPal integration.
Diego: How?
Diego: Stripe in phase one, PayPal in phase two, right after launch?
Alex: That's the sensible split. Phase one: guest checkout, Stripe hardening, vendor notifications, admin refunds. Phase two: PayPal.
Diego: Agreed.
Alex: Who writes the customer-facing copy for the new checkout?
Diego: I will. Keep it short.
Alex: Do you need help testing?
Diego: My team can test. Give us a checklist.
Alex: We'll deliver a test checklist with the build.
Diego: Perfect.
Alex: One risk: your pickup windows vary by vendor. Does checkout need pickup-time selection?
Diego: Oh yes, people choose a pickup slot. It exists already.
Alex: Does it work on mobile?
Diego: Barely. Small dropdowns.
Alex: We'll include mobile fixes for the slot picker in checkout work.
Diego: Great.
Alex: Let me summarize the proposed scope: guest checkout flow, Stripe payment hardening, mobile pickup-slot fixes, vendor notification emails for new orders/refunds/ready status, admin partial refunds, test checklist. PayPal split to phase two.
Diego: That's exactly it.
Alex: Exclusions: PayPal, split vendor payouts, inventory automation, SMS.
Diego: Right.
Alex: Any open questions from your side?
Diego: Just whether notifications can be branded with our logo.
Alex: Email templates can carry your logo. I'll check our platform's template settings first before promising anything custom.
Diego: If it's a setting, great.
Alex: I'll verify and note it in the proposal. Expect the scope and estimate by Monday.
Diego: Sounds good. Thanks Alex.
Alex: Thank you.
