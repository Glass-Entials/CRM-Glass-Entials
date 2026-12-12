# WhatsMarketing Template Contract — `measurement_photos_submitted`

## Purpose
Notifies the CRM user who originally scheduled/assigned a site measurement when the field technician successfully submits measurement photographs through the Technician Mobile Measurement Portal. This alert is configured independently of technician assignment notifications (`measurement_assignment`) under **Organization Settings → WhatsMarketing Webhook Management → Measurement Photo Submission Notification**.

## Recommended Meta / WhatsMarketing Template

- **Template Name:** `measurement_photos_submitted`
- **Event Type Key (`whatsmarketing_webhook_config.event_type`):** `measurement_photos_submitted`
- **Recipient Phone Variable:** `assignerphone` (normalized country-prefixed digits, e.g. `9198XXXXXXXX`)

### Message Body

```text
📸 *Measurement Photos Uploaded*

Technician: {{1}}
Customer: {{2}}
Reference: {{3}}
Photos Uploaded: {{4}}
Submitted At: {{5}}

The technician has successfully submitted the site measurement photos. Please review them in CRM.
```

> Note: Map WhatsMarketing template placeholders (`{{1}}`..`{{5}}` or named variables depending on your WhatsMarketing flow configuration) to the flat JSON webhook fields below.

## Outbound Webhook JSON Payload

Consistent with existing GlassEntials CRM WhatsMarketing webhooks, every dispatch posts a flat JSON object (`Content-Type: application/json`) over HTTPS with explicit connect/read timeouts and SSRF validation:

```json
{
  "event": "measurement_photos_submitted",
  "assignerphone": "919811000001",
  "assignername": "Kiran Coordinator",
  "technicianname": "Ramesh Field",
  "customername": "Skyview Penthouse",
  "referencenumber": "GLS-LEAD-2026-00042",
  "leadid": "GLS-LEAD-2026-00042",
  "photocount": "4",
  "submittedat": "12 Dec 2026, 06:05 PM",
  "leadurl": "https://glassentials.in/leads/42/workflow",
  "remarks": "Living room 4200mm x 2100mm"
}
```

## Field-to-CRM Mapping

| Webhook JSON Key | Description | CRM Source |
|---|---|---|
| `event` | Fixed event identifier | `"measurement_photos_submitted"` |
| `assignerphone` | Assigning CRM user's WhatsApp mobile number | Original assigner `Employee.phone_number` / fallback `User.phone_number` (normalized) |
| `assignername` | Name of assigning CRM user | `Employee.name` |
| `technicianname` | Field technician who uploaded photos | `MeasurementSubmission.employee.name` |
| `customername` | Lead / customer name | `Lead.name` |
| `referencenumber` | Human-readable lead reference code | `GLS-LEAD-<YYYY>-<lead_id:05d>` |
| `leadid` | Lead reference alias (consistent with `measurement_assignment`) | `GLS-LEAD-<YYYY>-<lead_id:05d>` |
| `photocount` | Number of photos uploaded (stringified custom var) | `str(MeasurementSubmission.photo_count)` |
| `submittedat` | Portal submission timestamp | `MeasurementSubmission.submitted_at` (`%d %b %Y, %I:%M %p`) |
| `leadurl` | Authenticated CRM lead workflow URL (zero portal tokens) | `<PUBLIC_BASE_URL>/leads/<lead_id>/workflow` |
| `remarks` | Technician remarks captured in portal | `MeasurementSubmission.remarks` (or `"-"`) |

## Operational Guarantees
1. **Strict Post-Commit Dispatch:** Executes only after `MeasurementPortalService.submit_portal_measurement()` commits cleanly; invalid/corrupted uploads, quota errors, and rejected 409 replays never trigger notifications.
2. **Never Sent to Technician:** Resolves the original assigning CRM user (`MeasurementPortalToken.created_by_id` → assignment log `created_by_id` → `LeadSystemLog` `measurement_scheduled` → non-technician `Lead.assigned_to` / `Lead.created_by`) and refuses dispatch if the resolved recipient ID or normalized phone matches the technician.
3. **Failure Isolation:** Webhook timeouts, HTTP errors, invalid JSON responses, or DB log commit errors never roll back a committed measurement submission.
4. **Idempotency:** Prevents duplicate sends per `(organization_id, lead_id, event_type, assignment_generation)` once a `SENT`, `UNKNOWN`, or `RETRY_IN_PROGRESS` log exists.
