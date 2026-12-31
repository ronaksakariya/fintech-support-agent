---
slug: transaction-limits
title: Transaction and ATM Limits
version: "1"
---

This is a fictional demo policy for Meridian. It describes sample payment and ATM limits by KYC level and how those limits reset. The amounts are invented for demonstration and are not real banking, regulatory, or payment-network limits.

## Minimum KYC limits

An account with minimum KYC can make a transaction of up to Rs. 10,000 per transaction and Rs. 25,000 per day. The per-transaction limit applies to each individual payment. The daily limit is the total amount of covered transactions during the day. A payment can be within the per-transaction limit and still be declined if the customer has already used the remaining daily allowance.

Minimum KYC also has a maximum account balance of Rs. 50,000 under the KYC policy. That balance cap is separate from payment limits. Reaching a transaction limit does not necessarily mean the account balance has reached its cap, and increasing the balance cap does not automatically change the published payment limits.

## Full KYC limits

An account with full KYC can make a transaction of up to Rs. 1,00,000 per transaction and Rs. 2,00,000 per day. The same distinction applies: a single transaction must remain within the per-transaction amount, and the total for the day must remain within the daily amount. A customer with full KYC can still be subject to a daily limit after several separate transactions.

Full KYC removes the balance cap stated in the KYC policy. It does not remove the transaction limits in this document. Customers should check their KYC level and recent transactions before assuming that a payment failed for a technical reason. An exceeded limit can prevent a transaction even when sufficient balance is available.

## ATM withdrawals

ATM withdrawals have a separate limit of Rs. 25,000 per day. This ATM limit is independent of the KYC-level payment limits above. It applies to the total ATM withdrawal amount in a day. The fees for ATM activity are described separately: the first 5 withdrawals in a month are free, and each additional withdrawal costs Rs. 21. A fee allowance does not increase the daily amount limit.

## Daily reset and temporary increases

Daily limits reset at midnight IST. Transactions counted for one day do not continue to consume that day’s allowance after the reset. The reset uses India Standard Time; customers should not assume that a different local time zone controls the reset. A transaction made around midnight should be checked against the displayed status and date in the account.

A request for a temporary limit increase takes 1 business day. The customer should allow that processing period and use the limit currently shown in the app until the request is approved and active. Submitting a request does not itself raise a limit. Meridian does not guarantee that every increase request will be approved or that an increased amount will apply retroactively to a declined payment.

## Questions about a declined payment

If a payment is declined, customers can check whether the account has reached its per-transaction or daily limit. They can also review the payment status to determine whether it is failed, pending, or successful. A pending payment may settle within 2 business days; if it remains pending after that, the customer should raise a complaint. A failed payment that was debited is reversed within 5 business days.

Customers should give support the payment amount, date, and displayed status when asking about a limit. They should not provide an OTP, PIN, CVV, password, or full card number. Support can explain the applicable published limit without asking for authentication secrets.
