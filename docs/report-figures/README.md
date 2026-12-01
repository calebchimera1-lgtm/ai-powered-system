# Screenshots for the report (Chapter 4, Figures 8–13)

Taken on 1 December 2026 from the running system (Docker), with the demonstration data.

| File | Figure |
|---|---|
| fig08a-login.png | Figure 8: Login screen |
| fig08b-home-store-manager.png | Figure 8: Role-based home (Store Manager: dashboard with money figures) |
| fig08c-home-cashier.png | Figure 8: Role-based home (Cashier: only till, own sales, assistant) |
| fig09a-receipt-capture-phone.png | Figure 9: Receipt capture on a phone (Take photo) |
| fig09b-receipt-confirmation.png | Figure 9: Receipt read and shown for confirmation |
| fig09c-receipt-approved-into-stock.png | Figure 9: Confirmed receipt received into stock |
| fig10a-mpesa-statement-import-progress.png | Figure 10: Statement being read in the background |
| fig10b-mpesa-statement-import-result.png | Figure 10: Import result (imported, duplicates, set aside, matched, cash in/out) |
| fig10c-mpesa-statement-transactions.png | Figure 10: Imported transactions, classified and matched to sales |
| fig11a-payment-request-enter-number.png | Figure 11: Remote payment request: customer number |
| fig11b-payment-request-waiting.png | Figure 11: Waiting for the customer’s PIN |
| fig11c-payment-request-paid.png | Figure 11: Paid, with the M-Pesa receipt number |
| fig11d-sale-receipt-with-mpesa-code.png | Figure 11: Sale receipt with the M-Pesa code |
| fig12-assistant-chat.png | Figure 12: Assistant chat (text) |
| fig12a-assistant-voice-listening.png | Figure 12: Speaking a question (microphone) |
| fig12b-assistant-voice-answer.png | Figure 12: Answer with Read aloud |
| fig13a-profit-and-loss.png | Figure 13: Profit and loss |
| fig13b-profit-calculator-selling-prices.png | Figure 13: Percentage profit calculator (selling prices) |
| fig13c-end-of-day-report.png | Figure 13: Daily sales (end-of-day) report |

Notes for honest captions:
- Figure 11: Safaricom was replaced by the included Daraja simulator (no Daraja credentials
  were available); everything else, including the callback handling, is the real system.
- Figure 12: the AI answer came from a local test service in the OpenAI format, not a real
  model; the product figures in it are the shop’s real records. Retake it with a real
  provider key (Administration → AI settings) for the final report.
- Figure 10: the statement is synthetic (sample-data/mpesa); the import ran in the real system.
- Figure 12 voice: the headless test browser has no microphone, so its speech engine was
  replaced by a stand-in that "heard" the sentence; the app's voice code is unchanged. On a
  real computer, Chrome or Edge uses the microphone.
