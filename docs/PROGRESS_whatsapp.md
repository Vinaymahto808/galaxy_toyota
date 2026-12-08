# WhatsApp brochure: progress notes

## 2026-12-04
- [done] human_bot/llm/whatsapp_send.py: providers dry (default) / meta (Cloud API template + DOCUMENT header) / webhook (BSP).
  Keys only from env or the root .env (WA_*), never logged; outbox log human_bot/data/whatsapp_outbox.jsonl.
- [done] human_bot/llm/toyota.py: is_brochure_ask() (broad intent: brochure spellings, catalogue, pdf, "details/specs/
  price list/photos/variants list bhejo", "send me the details"; negatives bill/invoice/booking confirmation/location),
  brochure_pdf() from crawl/pdfs.jsonl (Ebella none), wa.me click-to-chat + PDF buttons (Reply.actions),
  brochure flow: number -> read-back + opt-in ("Kya main is number par ... bhej doon?") -> yes -> send once per model+number
  per session; "bhej diya hai" only when the provider accepted; else "team bhej degi"; lead {type: brochure} always filed.
  Extra STT model spellings (icross, fortunar, legendar, crista).
- [done] server/app.py: SSE "actions" (https links only). web/embed.html: buttons under the answer (JS syntax OK).
- [done] tests/test_whatsapp_brochure.py; full human_bot/tests: 362 passed.
- [done] Playwright on 4062 (typed chat): "Fortuner ka brochure chahiye" -> green WhatsApp button
  (api.whatsapp.com/send?phone=919643101006&text=Hi, please send me the Toyota Fortuner brochure. on desktop, wa.me on touch)
  + PDF link galaxytoyota.in/assets/brochure/toyota-fortuner.pdf; "9876543210" -> read-back + opt-in; "haan" -> dry-run
  logged in the outbox + brochure lead filed (scratch files); no page errors. 4062 stopped afterwards.
- [done] Live bot restarted on 4001 only (run_toyota.ps1 -BotPort 4001); /chat check shows the actions event. 4060 stays off.
- [done] WHATSAPP_SETUP.md (Hinglish). Full human_bot/tests: 362 passed.
- Owner to do: WA_* keys in .env (Meta WABA or vendor webhook), approved document-header template; until then the
  team sends brochures from the leads file (whatsapp: dry_run).
