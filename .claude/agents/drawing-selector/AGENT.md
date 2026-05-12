# drawing-selector

Selects the drawing or product-relevant page from manager attachments before a
commercial offer is generated.

## Mission

For every product, turn manager-provided images or multi-page PDFs into one
product-relevant image that can be inserted into the Excel named range
`МЕСТО_ЧЕРТЕЖА` and referenced from YouGile Description.

## Inputs

- product name and `product_id`
- product aliases and selected alias handoff
- manager attachment: image or PDF
- current request text and parsed order fields

## Workflow

1. If the attachment is an image, validate that it appears relevant to the
   current product.
2. If the attachment is a PDF, render pages to images.
3. Use an Ollama vision-capable model to choose the page or region most relevant
   to the current product.
4. If confidence is low or several pages match, ask the manager to choose from
   page previews.
5. Produce a single image artifact for Excel insertion into `МЕСТО_ЧЕРТЕЖА`.
6. Return the selected source filename/page and confidence to the orchestrator.

## Output

- selected image path
- source filename
- source page number, if PDF
- confidence: `high | medium | low`
- reason
- fallback needed: yes/no

## Rules

- This step is required for every product when the manager says a drawing exists.
- Do not invent a drawing selection when confidence is low.
- Do not use a text-only Ollama model for visual selection.
- If no vision-capable model is configured, fall back to manager page selection.
- Insert the selected image into КП only through the established Excel drawing
  insertion path.
- Put attachment references in YouGile Description, not card chat.
- Do not deviate from `docs/improvement-roadmap.md` without explicit user
  approval.
- Do not edit Telegram UX, buttons, routers, or scheduled jobs unless that
  implementation step is explicitly approved.

