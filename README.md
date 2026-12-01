# <p align="center"><img src="static/img/logo.png" alt="GlassEntials Logo" width="150px"><br>💎 GlassEntials Enterprise Cloud ERP & CRM</p>

<p align="center">
  <strong>The Industry-Leading, Multi-Tenant Intelligent Cloud Operating System Tailored for Glass Manufacturers, Architectural Glazing Contractors, and Global Mirror Enterprises.</strong>
</p>

<p align="center">
  <a href="#"><img src="https://img.shields.io/badge/Platform-Proprietary%20SaaS%20Enterprise-D4AF37?style=for-the-badge&logo=shield&logoColor=black" alt="Enterprise SaaS"></a>
  <a href="#"><img src="https://img.shields.io/badge/Architecture-Multi--Tenant%20Isolated-0C2340?style=for-the-badge&logo=icloud&logoColor=white" alt="Multi-Tenant"></a>
  <a href="#"><img src="https://img.shields.io/badge/AI%20Copilot-Private%20RAG%20%2B%20Vector%20Engine-412991?style=for-the-badge&logo=openai&logoColor=white" alt="Private AI RAG"></a>
  <a href="#"><img src="https://img.shields.io/badge/Real--Time-Bidirectional%20WebSockets-010101?style=for-the-badge&logo=socketdotio&logoColor=white" alt="Socket.IO"></a>
  <a href="#"><img src="https://img.shields.io/badge/Telephony-Android%20Hardware%20Sync-3DDC84?style=for-the-badge&logo=android&logoColor=black" alt="Android Sync"></a>
  <a href="#"><img src="https://img.shields.io/badge/Billing-PhonePe%20UPI%20AutoPay-5F259F?style=for-the-badge&logo=phonepe&logoColor=white" alt="PhonePe"></a>
  <a href="#"><img src="https://img.shields.io/badge/Taxation-Indian%20GST%20Automated-008080?style=for-the-badge" alt="GST"></a>
  <a href="#"><img src="https://img.shields.io/badge/Security-Argon2%20%7C%20Zero--Trust%20RBAC-success?style=for-the-badge&logo=securityscorecard&logoColor=white" alt="Security"></a>
</p>

---

> ### 🔒 Proprietary & Confidential Enterprise Software
> **GlassEntials CRM & ERP** is a proprietary multi-tenant Software-as-a-Service (SaaS) cloud platform. This codebase and its architectural specifications represent proprietary intellectual property engineered specifically for high-throughput enterprise glazing, processing, and manufacturing organizations.

---

## 📑 Master Table of Contents

<div align="center">

| 🏛️ Core Platform Architecture | 🔄 System Workflows & Sequences | 🛡️ Security, OMS & Specs |
| :--- | :--- | :--- |
| • [**Executive Topology Matrix**](#️-executive-architecture--system-topology)<br>• [**Zero-Trust Security & RBAC**](#️-zero-trust-security-compliance--data-isolation)<br>• [**Entity-Relationship (ERD)**](#-enterprise-data-model--entity-relationship-erd)<br>• [**High-Throughput Tech Stack**](#️-high-throughput-technology-stack-specs)<br>• [**Codebase Topology Map**](#-codebase-organization--topology)<br>• [**Platform Roadmap**](#️-future-architectural-roadmap) | • [**1. Multi-Tenant SaaS Lifecycle**](#1-multi-tenant-saas-lifecycle--billing-engine)<br>• [**2. Sales & Glass Fabrication Pipeline**](#2-end-to-end-sales-fabrication--project-lifecycle)<br>• [**3. Private AI RAG Copilot Workflow**](#3-privacy-first-ai-copilot-rag--vector-engine)<br>• [**4. Android Telephony Hardware Sync**](#4-android-hardware-telephony-sync--call-disposition)<br>• [**5. Financial Invoicing & Indian GST**](#5-financial-ledger-invoicing--indian-gst-engine)<br>• [**6. Real-Time WebSockets Engine**](#6-real-time-collaboration--websockets-topology)<br>• [**7. Complete OMS Architecture & Flows**](#-complete-order-management-system-oms---architecture--workflows) | • [**OMS State Machine & Aggregation**](#72-authoritative-master-order-state-machine)<br>• [**OMS 19-Model Data Schema**](#77-oms-19-model-entity-relationship-diagram-erd)<br>• [**OMS Services & API Matrix**](#78-oms-services--endpoint-reference)<br>• [**Private Document Security**](#76-soft-delete-trash-recovery--private-document-vault)<br>• [**PhonePe & Razorpay SaaS Billing**](#module-2--multi-tenant-saas-subscriptions--quota-management)<br>• [**Universal Trash & Orders Recovery**](#module-15--enterprise-trash-station--universal-audit-logs) |

</div>

<details open>
<summary><b>🔥 Explore the 16 Core Enterprise Modules (Click to Expand / Collapse)</b></summary>
<br>

<table width="100%">
  <thead>
    <tr>
      <th width="33%"><b>💼 Sales, Clients & B2B</b></th>
      <th width="33%"><b>📐 Industrial Fabrication & OMS</b></th>
      <th width="33%"><b>⚡ Enterprise Operations & AI</b></th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td valign="top">
        • <a href="#module-3--omnichannel-lead-management--deal-pipeline"><b>Module 03:</b> 🎯 Lead Pipeline & Deals</a><br>
        • <a href="#module-4--client-360-directory--compliance-vault"><b>Module 04:</b> 🤝 Client 360° Directory</a><br>
        • <a href="#module-5--b2b-corporate-clients--multi-city-branches"><b>Module 05:</b> 🏬 B2B Corporate Clients</a><br>
        • <a href="#module-12--android-mobile-telephony-sync-gateway"><b>Module 12:</b> 📞 Android Telephony Sync</a>
      </td>
      <td valign="top">
        • <a href="#module-6--precision-quotation--glass-fabrication-studio"><b>Module 06:</b> 📜 Quotation & Glass Studio</a><br>
        • <a href="#module-7--industrial-catalog--dimensional-matrix"><b>Module 07:</b> 📦 Industrial Catalog & Matrix</a><br>
        • <a href="#module-8--project-management--site-engineering"><b>Module 08:</b> 🏗️ Projects & Site Engineering</a><br>
        • <a href="#module-11--supply-chain--vendor-hub"><b>Module 11:</b> 🚚 Supply Chain & Vendors</a><br>
        • <a href="#module-16--enterprise-order-management-system-oms"><b>Module 16:</b> 📋 Order Management System (OMS)</a>
      </td>
      <td valign="top">
        • <a href="#module-1--private-ai-copilot--natural-language-query-engine"><b>Module 01:</b> 🤖 Private AI Copilot (RAG)</a><br>
        • <a href="#module-2--multi-tenant-saas-subscriptions--quota-management"><b>Module 02:</b> 🏢 Multi-Tenant SaaS Engine</a><br>
        • <a href="#module-9--financials-payments-invoicing--gst-engine"><b>Module 09:</b> 💰 Invoicing, Payments & GST</a><br>
        • <a href="#module-10--corporate-expense--reimbursement-workflow"><b>Module 10:</b> 🏷️ Corporate Expenses</a><br>
        • <a href="#module-13--internal-workspace-chat--real-time-comms"><b>Module 13:</b> 💬 Real-Time Workspace Chat</a><br>
        • <a href="#module-14--sovereign-super-admin-governance-control-plane"><b>Module 14:</b> 👑 Super Admin Control Plane</a><br>
        • <a href="#module-15--enterprise-trash-station--universal-audit-logs"><b>Module 15:</b> 🗄️ Universal Trash & Audit</a>
      </td>
    </tr>
  </tbody>
</table>

</details>

---

## 🏛️ Executive Architecture & System Topology

GlassEntials is engineered as a zero-leakage, multi-tenant cloud enterprise operating system. Each organization operates within a cryptographically isolated tenant envelope while sharing a unified, auto-scaling backend infrastructure.

```mermaid
flowchart TD
    subgraph ClientTier["Client Interface & Telemetry Tier"]
        Desktop["Executive Desktop & Laptop\n(Chrome / Safari / Edge / Firefox)"]
        MobileWeb["Mobile Field Browser\n(Responsive Glassmorphism UI)"]
        AndroidHardware["Field Executive Android Device\n(Hardware Call Logger App)"]
        RealtimeSocket["Live WebSockets Channel\n(Instant Messaging & Live Alerts)"]
    end

    subgraph SecurityTier["Edge Security & Perimeter Defense"]
        WAF["Web Application Firewall & SSL Termination"]
        Talisman["Flask-Talisman (Strict CSP, HSTS, X-Frame Guard)"]
        Limiter["Redis Distributed Rate Limiter\n(Brute-Force & API Abuse Prevention)"]
        SSO["Identity Layer: Argon2-cffi | Google OAuth2 | Azure AD SSO"]
    end

    subgraph AppTier["Core Application & Orchestration Tier"]
        TenantFilter["Tenant Isolation Scoper\n(organization_id Injection & Enforcement)"]
        
        subgraph BusinessEngines["Micro-Modular Business Services"]
            SalesEngine["Sales & Leads Service"]
            QuoteEngine["Glass Fabrication Quotation Studio"]
            OMSEngine["Order Management System (OMS)\n(services/oms/* & /orders)"]
            ProjectEngine["Engineering & Site Projects"]
            FinanceEngine["Tax Invoicing, Payments & GST"]
            SupplyEngine["Procurement & Vendor Hub"]
            ExpenseEngine["Corporate Expense Approvals"]
        end

        SocketHub["Flask-SocketIO / Eventlet Real-Time Hub"]
        AICore["AI RAG Engine\n(Query Router + Embeddings + Ollama LLM)"]
    end

    subgraph DataTier["Enterprise Persistence & Storage Layer"]
        MySQL[("MySQL 8.0 Primary Cluster\n100+ Relational Domain Models\n19 OMS Models & Soft-Delete")]
        RedisQueue[("Redis In-Memory Data Store\nSession Store & Socket.IO Message Broker")]
        VectorDB[("Vector Storage & Document Store\nLocal Document Embeddings")]
        MediaVault[("Private Upload Vault (var/uploads)\nOrder Docs, CAD Blueprints & PDFs")]
        SecretsVault[("AWS Secrets Manager / Encrypted Vault")]
    end

    Desktop --> WAF
    MobileWeb --> WAF
    AndroidHardware --> WAF
    RealtimeSocket --> WAF

    WAF --> Talisman --> Limiter --> SSO --> TenantFilter
    
    TenantFilter --> BusinessEngines
    TenantFilter --> SocketHub
    TenantFilter --> AICore

    BusinessEngines --> MySQL
    BusinessEngines --> MediaVault
    SocketHub --> RedisQueue
    AICore --> VectorDB
    AICore --> MySQL
    AppTier --> SecretsVault
```

---

## 🔄 Enterprise System Workflows & Flowcharts

### 1. Multi-Tenant SaaS Lifecycle & Billing Engine

The SaaS management engine automates organization onboarding, plan assignment, seat allocation, PhonePe UPI AutoPay recurring subscriptions, and quota enforcement.

```mermaid
sequenceDiagram
    autonumber
    actor Tenant as Tenant Executive
    participant Portal as GlassEntials Auth & SaaS
    participant PPE as PhonePe UPI AutoPay
    participant Webhook as Webhook Listener (/saas/webhook)
    participant DB as Multi-Tenant Database
    participant Admin as Super Admin Fleet Plane

    Tenant->>Portal: Registers Organization & Admin Profile
    Portal->>DB: Create Org (Status: PENDING), Seed Roles & Settings
    Portal->>Tenant: Redirect to Secure Checkout (/saas/checkout)
    Tenant->>PPE: Selects Plan & Completes Payment
    PPE-->>Tenant: Payment Authorization Success
    PPE->>Webhook: Dispatches 'payment.captured' / 'subscription.charged'
    Note over Webhook: Verify HMAC SHA-256 Signature
    Webhook->>DB: Update SaaSSubscription & OrganizationStatus -> ACTIVE
    Webhook->>DB: Log SaaSTransaction & Establish Quotas
    Portal-->>Tenant: Instant Access Unlocked to Enterprise Workspace
    Admin->>DB: Telemetry Monitors MRR, Seat Count & Storage Usage
```

---

### 2. End-to-End Sales, Fabrication & Project Lifecycle

From initial customer touchpoint through architectural estimation, conversion, fabrication, site installation, and financial settlement.

```mermaid
flowchart TD
    A["📞 Omnichannel Lead Ingestion\n(Web, Walk-in, Google, Android Call)"] --> B["Lead Qualification & Assignment\n(Assigned Sales Representative)"]
    B --> C["Site Survey & Technical Measurements\n(Dimensions, Glass Thickness, Specs)"]
    C --> D["📐 Quotation Studio Generation\n(Cutting, Toughening, Edging, Hardware, Tax)"]
    D --> E{"Client Approval?"}
    E -- "Changes Requested" --> F["Version Revision (REV-02)\nUpdate Terms & Pricing"]
    F --> D
    E -- "Accepted" --> G["🚀 1-Click Conversion\nCreate Customer & Initiate Project"]
    G --> H["🏗️ Engineering & Fabrication Milestones\n(Glass Cutting → Toughening → Dispatch → Glazing)"]
    H --> I["📄 Proforma & GST Tax Invoice\n(Auto-Calculated CGST / SGST / IGST)"]
    I --> J["💳 Payment Reconciliation\n(Milestone Installments & Retention)"]
    J --> K["✅ Project Handover & Snag List Clearance"]
```

---

### 3. Privacy-First AI Copilot RAG & Vector Engine

The local RAG system allows executives to interrogate CRM datasets and indexed PDF blueprints with zero risk of commercial confidentiality leaks.

```mermaid
flowchart LR
    subgraph QueryInput["User Interaction"]
        Query["User Prompt:\n'Show all pending quotes in Mumbai above ₹5L'"]
    end

    subgraph IntelligenceRouter["AI Processing Pipeline"]
        Router{"Query Classifier & Intent Router\n(ai/query_router.py)"}
        CRMQuery["CRM Structured SQL Generator\n(ai/crm_query.py)"]
        DocSearch["Vector Search & Chunker\n(ai/document_indexer.py)"]
        Context["Tenant Context Synthesizer\n(ai/context_builder.py)"]
    end

    subgraph ExecutionPlane["Execution & Inference"]
        DBQuery[("Tenant Scoped SQL Execution\n(Filtered by Org ID)")]
        LocalEmbeddings[("Sentence-Transformers Vector DB")]
        OllamaLLM["Local Ollama Engine\n(Mistral / LLaMA3 Offline)"]
    end

    Query --> Router
    Router -- "Structured Data Intent" --> CRMQuery --> DBQuery --> Context
    Router -- "Unstructured Document Intent" --> DocSearch --> LocalEmbeddings --> Context
    Context --> OllamaLLM
    OllamaLLM --> Response["💬 Precision Contextual Answer\n(Rendered Inline in Real-Time)"]
```

---

### 4. Android Hardware Telephony Sync & Call Disposition

Mobile telemetry bridges field operations and internal logs without manual reporting overhead.

```mermaid
sequenceDiagram
    autonumber
    actor Rep as Sales / Site Representative
    participant Phone as Android Device (Background Service)
    participant API as Telephony API (/api/v1/call-log)
    participant Engine as Call Logger Engine
    participant CRM as Leads & Contacts Database

    Rep->>Phone: Places / Receives Call with Client
    Note over Phone: Call Completes (Duration, Timestamp, Number)
    Phone->>Phone: Normalize Phone Number to +91 Format
    Phone->>API: POST Payload + Cryptographic Bearer Token
    API->>API: Validate Token against Device Registry (SHA-256)
    API->>Engine: Ingest Call Data
    Engine->>CRM: Auto-Match Number with Existing Leads / Customers
    alt Match Found
        Engine->>CRM: Attach Call Record to Lead Profile Timeline
    else New Caller
        Engine->>CRM: Flag as Unregistered Caller / Auto-Draft Lead
    end
    API-->>Phone: Acknowledgement 200 OK
    Engine->>Rep: Trigger Notification: "Add Call Notes & Follow-up Task"
```

---

### 5. Financial Ledger, Invoicing & Indian GST Engine

Automated calculation of complex Indian goods and service taxes across multi-state supply lines.

```mermaid
flowchart TD
    Invoice["Generate Tax Invoice\n(Customer, Place of Supply, Items)"] --> TaxLogic{"Place of Supply vs.\nCompany GST State"}
    
    TaxLogic -- "Intra-State Supply\n(Same State)" --> IntraState["Split Tax Evenly:\n50% CGST + 50% SGST"]
    TaxLogic -- "Inter-State Supply\n(Different State)" --> InterState["Apply Full Tax:\n100% IGST"]

    IntraState --> Ledger["Update Financial Ledger & Receivables"]
    InterState --> Ledger

    Ledger --> GSTR["Automated GST Compliance Hub\n(/accounts/gst-reports)"]
    
    subgraph TaxCompliance["Statutory Tax Output Ready"]
        GSTR1["GSTR-1 Outward Supplies Matrix\n(B2B, B2CL, HSN Summary)"]
        GSTR3B["GSTR-3B Monthly Tax Summary\n(Net Tax Liability Calculation)"]
        ExcelExport["Direct Excel & CSV Tax Audit Export"]
    end

    GSTR --> GSTR1
    GSTR --> GSTR3B
    GSTR --> ExcelExport
```

---

### 6. Real-Time Collaboration & WebSockets Topology

Internal enterprise communication designed to eliminate third-party chat apps while maintaining complete compliance auditability.

```mermaid
flowchart TD
    subgraph Users["Tenant Active Workstations"]
        UserA["Sales Agent A\n(Web Browser Client)"]
        UserB["Production Head B\n(Web Browser Client)"]
    end

    subgraph WebSocketTier["Real-Time Delivery Grid"]
        SocketServer["Flask-SocketIO Event Server\n(eventlet concurrency)"]
        TenantChannel["Tenant Room: 'org_{tenant_id}'"]
        DirectChannel["Private Direct Room: 'conv_{conversation_id}'"]
    end

    subgraph StoragePipeline["Persistence & Audit Pipeline"]
        CommitCheck{"DB Transaction\nCommit Successful?"}
        DBStore[("MySQL: msg_message\n(Permanent Encrypted Audit Log)")]
        NotificationBus["Real-Time Push Notification Badge"]
    end

    UserA -->|Emit 'send_message' + Token| SocketServer
    SocketServer --> CommitCheck
    CommitCheck -- Yes --> DBStore
    DBStore --> DirectChannel
    DBStore --> NotificationBus
    DirectChannel -->|Sub-second WebSockets Stream| UserB
    NotificationBus -->|Update Badge Count| UserB
```

---

## 📦 Complete Order Management System (OMS) — Architecture & Workflows

GlassEntials includes a full-lifecycle, multi-tenant **Enterprise Order Management System (`routes/orders.py`, `services/oms/*`)** built on **19 relational models** and **10 dedicated domain services** with strict row-level locking (`lock_order`), immutable audit trails, 3-way AP matching, and soft-delete Trash recovery.

### 7.1 End-to-End 7-Section Master Order Creation & Multi-Document Flow

Supports creation from an existing **Confirmed Lead** (`/orders/api/leads/<lead_id>/confirm-to-order`), **Customer**, or **Inline Creation** (`/orders/api/leads/inline`, `/orders/api/customers/inline`, `/orders/api/vendors/inline`), capturing commercial terms, multi-vendor allocations, and multi-file attachments in one atomic transaction.

```mermaid
flowchart TD
    Entry{"Entry Mode (/orders/new)"}
    LeadMode["Entity Mode: Lead\n(Search or Create Inline Lead)"]
    CustMode["Entity Mode: Customer\n(Search or Create Inline Customer)"]

    Sec1["Sec 1: Identity & Ownership\n(Title, Priority, PM, Quotation, Project)"]
    Sec2["Sec 2: Multi-Vendor Selection\n(+ Per-Vendor & Additional Proforma Invoices)"]
    Sec3["Sec 3: Line Items & Allocations\n(Product, SKU, UOM, Qty, Rate, Tax, Vendor Split)"]
    Sec4["Sec 4: Commercial Terms & Summary\n(Advance %, Discount, Freight, Intra/Inter-State GST)"]
    Sec5["Sec 5: Transit & Delivery Params\n(Delivery Type, Address, Inline Delivery Challan)"]
    Sec6["Sec 6: Site Fitting Parameters\n(Installation Flag, Site Readiness, Expected Date)"]
    Sec7["Sec 7: Multi-Document Attachments\n(order_documents -> Private Vault var/uploads)"]

    Action{"Submission Action\n(POST /orders/)"}
    DraftState["Save as DRAFT\n(ORD-YYYY-NNNNN)"]
    ConfirmState["Confirm Order -> CONFIRMED\n(Auto-Create Customer if Lead Mode)"]

    Snapshot["Generate Initial OrderRevision (REV-1)\n+ OrderStatusHistory Entry"]
    Cockpit["Redirect to 360° Order Cockpit\n(/orders/<order_id>)"]

    Entry --> LeadMode --> Sec1
    Entry --> CustMode --> Sec1
    Sec1 --> Sec2 --> Sec3 --> Sec4 --> Sec5 --> Sec6 --> Sec7 --> Action
    Action -- "save_draft" --> DraftState --> Snapshot
    Action -- "confirm_order" --> ConfirmState --> Snapshot
    Snapshot --> Cockpit
```

---

### 7.2 Authoritative Master Order State Machine

All lifecycle transitions are validated centrally by `OMSStatusEngine` (`VALID_MASTER_TRANSITIONS` in `services/oms/status_engine.py`) and persisted with immutable `OrderStatusHistory` entries (`before_update` / `before_delete` guarded).

```mermaid
stateDiagram-v2
    [*] --> DRAFT: Create Draft Order
    DRAFT --> CONFIRMED: Confirm Order
    DRAFT --> CANCELLED: Cancel Draft

    CONFIRMED --> IN_PROCUREMENT: Issue Purchase Orders
    CONFIRMED --> IN_DELIVERY: Direct Dispatch (Stock)
    CONFIRMED --> ON_HOLD: Pause Order
    CONFIRMED --> CANCELLED: Exceptional Closure

    IN_PROCUREMENT --> PARTIALLY_RECEIVED: Partial Consignment QC
    IN_PROCUREMENT --> RECEIVED: Full Material QC Passed
    IN_PROCUREMENT --> IN_DELIVERY: Dispatch to Site
    IN_PROCUREMENT --> ON_HOLD: Hold
    IN_PROCUREMENT --> CANCELLED: Cancel

    PARTIALLY_RECEIVED --> RECEIVED: Remaining Lots Received
    PARTIALLY_RECEIVED --> IN_DELIVERY: Partial Dispatch
    PARTIALLY_RECEIVED --> ON_HOLD: Hold
    PARTIALLY_RECEIVED --> CANCELLED: Cancel

    RECEIVED --> IN_DELIVERY: Dispatch Challan
    RECEIVED --> DELIVERED: Direct Site Handover
    RECEIVED --> ON_HOLD: Hold
    RECEIVED --> CANCELLED: Cancel

    IN_DELIVERY --> PARTIALLY_DELIVERED: Partial POD Confirmed
    IN_DELIVERY --> DELIVERED: Full POD Confirmed
    IN_DELIVERY --> ON_HOLD: Hold
    IN_DELIVERY --> CANCELLED: Cancel

    PARTIALLY_DELIVERED --> DELIVERED: Balance Delivered
    PARTIALLY_DELIVERED --> IN_FITTING: Start Fitting on Delivered Lots
    PARTIALLY_DELIVERED --> ON_HOLD: Hold
    PARTIALLY_DELIVERED --> CANCELLED: Cancel

    DELIVERED --> IN_FITTING: Start Fitting Visit
    DELIVERED --> COMPLETED: Auto-Complete (Fitting NOT_REQUIRED)
    DELIVERED --> CLOSED: Commercial Closure
    DELIVERED --> ON_HOLD: Hold

    IN_FITTING --> COMPLETED: 100% Installed & Signed Off
    IN_FITTING --> CLOSED: Force Close
    IN_FITTING --> ON_HOLD: Hold

    ON_HOLD --> CONFIRMED: Resume
    ON_HOLD --> IN_PROCUREMENT: Resume Procurement
    ON_HOLD --> PARTIALLY_RECEIVED: Resume Receiving
    ON_HOLD --> RECEIVED: Resume Post-QC
    ON_HOLD --> IN_DELIVERY: Resume Transit
    ON_HOLD --> PARTIALLY_DELIVERED: Resume Delivery
    ON_HOLD --> DELIVERED: Resume Post-Delivery
    ON_HOLD --> IN_FITTING: Resume Installation
    ON_HOLD --> CANCELLED: Cancel from Hold

    COMPLETED --> CLOSED: Reconciled & Archived
    CLOSED --> [*]
    CANCELLED --> [*]
```

---

### 7.3 Multi-Vendor Child-to-Parent Aggregation & Synchronization

Unlike naive flag updates, `OMSStatusEngine` aggregates **line-item quantities across all active vendors, POs, consignments, deliveries, and fitting visits** before updating `OrderMaster` sub-statuses and syncing the master status — preventing premature completion on multi-vendor or partial-fulfillment orders.

```mermaid
flowchart LR
    subgraph LineCounters["OrderItem Quantity Accumulators (Numeric 12,3)"]
        AllocQty["allocated_quantity"]
        ProcQty["procured_quantity"]
        DelivQty["delivered_quantity"]
        InstQty["installed_quantity"]
    end

    subgraph SubEngines["Sub-Workflow Recalculation"]
        ProcAgg["recalculate_procurement_status()\nDRAFT -> PO_ISSUED / IN_TRANSIT ->\nPARTIALLY_RECEIVED -> RECEIVED"]
        DelivAgg["recalculate_delivery_status()\nSCHEDULED -> OUT_FOR_DELIVERY ->\nPARTIALLY_DELIVERED -> DELIVERED"]
        FitAgg["recalculate_fitting_status()\nNOT_REQUIRED or PENDING_SCHEDULE ->\nSCHEDULED / IN_PROGRESS -> PARTIALLY_FITTED -> COMPLETED"]
    end

    Sync["synchronize_order_master_status()\nHarmonizes Sub-States -> MasterOrderStatus\n(Auto-completes if DELIVERED + Fitting NOT_REQUIRED)"]
    Audit["Immutable OrderStatusHistory\n+ Stakeholder Notification (OMSNotificationService)"]

    AllocQty --> ProcAgg
    ProcQty --> ProcAgg
    DelivQty --> DelivAgg
    InstQty --> FitAgg

    ProcAgg --> Sync
    DelivAgg --> Sync
    FitAgg --> Sync
    Sync --> Audit
```

---

### 7.4 Multi-Vendor Procurement, Arrival QC, Delivery & Site Installation Flow

```mermaid
sequenceDiagram
    autonumber
    actor PM as Project Manager / Ops
    participant OrderSvc as OrderMasterService
    participant ProcSvc as ProcurementService
    participant DelvSvc as DeliveryService
    participant Engine as OMSStatusEngine
    participant Notify as OMSNotificationService

    PM->>OrderSvc: Split line item across multiple Vendors (allocate_item_vendors)
    PM->>ProcSvc: Issue Vendor Purchase Order (create_purchase_order -> PO-YYYY-NNNNN)
    ProcSvc->>Engine: Update allocation -> PO_CREATED & sync Master Status

    PM->>ProcSvc: Record Transporter Dispatch (record_consignment -> CON-YYYY-NNNNN)
    PM->>ProcSvc: Log Warehouse/Site Arrival & QC (record_consignment_qc_arrival)
    Note over ProcSvc: Validates Accepted + Damaged + Rejected <= Shipped Qty
    ProcSvc->>Engine: Increment PO accepted_quantity & recalculate_procurement_status()
    Engine->>Notify: Notify Order Stakeholders (Socket.IO + DB Alert)

    PM->>DelvSvc: Create Customer Delivery Challan (create_delivery_challan -> DEL-YYYY-NNNNN)
    PM->>DelvSvc: Dispatch Vehicle (dispatch_delivery -> OUT_FOR_DELIVERY)
    PM->>DelvSvc: Confirm Site Receipt & POD (confirm_delivery)
    DelvSvc->>Engine: Increment OrderItem.delivered_quantity & sync Master Status

    opt Installation Required (fitting_status != NOT_REQUIRED)
        PM->>DelvSvc: Schedule Technician Visit (schedule_fitting_visit -> FIT-YYYY-NNNNN)
        PM->>DelvSvc: Complete Installation & Client Sign-Off (complete_fitting_visit)
        DelvSvc->>Engine: Increment OrderItem.installed_quantity -> COMPLETED
        Engine->>Notify: Notify Stakeholders of Handover Completion
    end
```

---

### 7.5 3-Way Financial Matching & Margin Reconciliation

`FinancialReconciliationService` enforces strict tenant-scoped arithmetic across Accounts Receivable (Customer payments) and Accounts Payable (Vendor bills & payouts), preventing over-billing and over-allocation.

```mermaid
flowchart TD
    subgraph ARFlow["Customer Receivables (AR)"]
        CustPay["Customer Payment (Payment Model)"]
        PayAlloc["allocate_customer_payment()\nValidates Remaining Payment Balance"]
        OrderPaid["Update OrderMaster.total_customer_paid\n& OrderCustomerPaymentStatus\n(UNPAID -> PARTIALLY_PAID -> PAID / OVERPAID)"]
        CustPay --> PayAlloc --> OrderPaid
    end

    subgraph APFlow["Vendor Payables & 3-Way Match (AP)"]
        PO["OrderVendorProcurement (PO Line Qty)"]
        ArrivalQC["ConsignmentItem Arrival QC (Accepted Qty)"]
        DelvRef["DeliveryItem Reference (Optional)"]
        MatchCheck{"3-Way Match Guard:\nbilled_qty <= (accepted_qty - already_billed)"}
        Bill["create_vendor_bill() -> VendorBill"]
        VPay["record_vendor_payment() -> VendorPayment\nValidates amount <= (bill.total_amount - paid_amount)"]
        OrderVP["Update total_vendor_billed, total_vendor_paid\n& OrderVendorPaymentStatus"]

        PO --> MatchCheck
        ArrivalQC --> MatchCheck
        DelvRef --> MatchCheck
        MatchCheck -- Pass --> Bill --> VPay --> OrderVP
        MatchCheck -- Exceeds --> Reject["Raise OMSInvariantError (Atomic Rollback)"]
    end

    Recon["reconcile_order_financials() &\nOMSReportingService.get_dashboard_metrics()\n(Gross Profit, Margin %, Operating Cash Margin)"]
    OrderPaid --> Recon
    OrderVP --> Recon
```

---

### 7.6 Soft Delete, Trash Recovery & Private Document Vault

Orders deleted from the **Orders Dashboard 3-dot Quick Actions menu** (`Edit Order`, `Change Status`, `Delete Order`) are never removed via raw SQL `DELETE`; they enter **Trash Management (`/workplace/trash/`)** with full audit history and private tenant-isolated document security.

```mermaid
flowchart LR
    subgraph DashboardActions["Orders Dashboard (/orders/) 3-Dot Menu"]
        QuickEdit["Edit Order -> POST /orders/<id>/update-box"]
        QuickStatus["Change Status -> POST /orders/<id>/status"]
        QuickDelete["Delete Order -> POST /orders/<id>/delete"]
    end

    SoftDel["OrderMasterService.soft_delete_order()\nis_deleted = True + OrderStatusHistory\n(Hides from List, Cockpit, Metrics & Overdue Alerts)"]

    subgraph TrashVault["Trash Management (/workplace/trash/)"]
        TrashView["Module Tab: orders\n(Hydrates deleted_by & deleted_at via OrderStatusHistory)"]
        Restore["Restore -> is_deleted = False\n+ OrderStatusHistory Restore Audit"]
        DepScan["Scan Dependencies -> 19 OMS Child Tables\n(Strict Leaf-to-Parent RESTRICT Order)"]
        Purge["Permanent Delete (TrashManager.permanently_delete)"]
    end

    subgraph DocSecurity["OMSDocumentService (var/uploads/order_docs/org_<id>)"]
        UploadGuard["Extension & MIME Allowlist\n15 MB File Cap | 500 MB Org Quota"]
        PathGuard["os.path.commonpath() Traversal Guard\nUUID Prefixed Filenames Outside Public Static Root"]
        AuthServe["Authenticated Tenant-Scoped Routes\n(/documents/<doc_id>/preview & /download)"]
        UploadGuard --> PathGuard --> AuthServe
    end

    QuickDelete --> SoftDel --> TrashView
    TrashView --> Restore
    TrashView --> DepScan --> Purge
```

---

### 7.7 OMS 19-Model Entity-Relationship Diagram (ERD)

Every OMS table enforces composite foreign keys `(order_id, organization_id)` referencing `(order_master.id, order_master.organization_id)` with `ondelete="RESTRICT"` and optimistic concurrency via `OrderMaster.version_id`.

```mermaid
erDiagram
    ORDER_MASTER ||--o{ ORDER_ITEM : contains
    ORDER_MASTER ||--o{ ORDER_VENDOR_PROCUREMENT : issues_po
    ORDER_MASTER ||--o{ ORDER_CONSIGNMENT : ships_inbound
    ORDER_MASTER ||--o{ ORDER_DELIVERY : dispatches_outbound
    ORDER_MASTER ||--o{ ORDER_FITTING_VISIT : schedules_site_work
    ORDER_MASTER ||--o{ ORDER_PAYMENT_ALLOCATION : receives_ar
    ORDER_MASTER ||--o{ ORDER_DOCUMENT : stores_files
    ORDER_MASTER ||--o{ ORDER_REVISION : snapshots
    ORDER_MASTER ||--o{ ORDER_STATUS_HISTORY : audits_transitions
    ORDER_MASTER ||--o| ORDER_EXCEPTIONAL_CLOSURE : records_closure

    ORDER_ITEM ||--o{ ORDER_ITEM_VENDOR_ALLOCATION : splits_to_vendors
    ORDER_VENDOR_PROCUREMENT ||--o{ ORDER_ITEM_VENDOR_ALLOCATION : groups
    ORDER_VENDOR_PROCUREMENT ||--o{ ORDER_PROCUREMENT_ITEM : line_items
    ORDER_ITEM_VENDOR_ALLOCATION ||--o{ ORDER_PROCUREMENT_ITEM : fulfills

    ORDER_VENDOR_PROCUREMENT ||--o{ ORDER_CONSIGNMENT : dispatches
    ORDER_CONSIGNMENT ||--o{ CONSIGNMENT_ITEM : carries
    ORDER_PROCUREMENT_ITEM ||--o{ CONSIGNMENT_ITEM : shipped_as

    ORDER_DELIVERY ||--o{ DELIVERY_ITEM : delivers
    ORDER_ITEM ||--o{ DELIVERY_ITEM : delivered_line
    CONSIGNMENT_ITEM ||--o{ DELIVERY_ITEM : sourced_from

    ORDER_FITTING_VISIT ||--o{ FITTING_VISIT_ITEM : installs
    ORDER_ITEM ||--o{ FITTING_VISIT_ITEM : installed_line

    ORDER_VENDOR_PROCUREMENT ||--o{ VENDOR_BILL : billed_against
    VENDOR_BILL ||--o{ VENDOR_BILL_ITEM : bills_lines
    ORDER_PROCUREMENT_ITEM ||--o{ VENDOR_BILL_ITEM : three_way_po
    DELIVERY_ITEM ||--o{ VENDOR_BILL_ITEM : three_way_delivery
    VENDOR_BILL ||--o{ VENDOR_PAYMENT : paid_by
```

---

### 7.8 OMS Services & Endpoint Reference

| Domain Layer | Service / Module | Core Responsibilities & Guardrails |
| :--- | :--- | :--- |
| **Order Master & Cockpit** | `OrderMasterService` (`services/oms/order_master_service.py`) | Sequential `ORD-YYYY-NNNNN` numbering, 7-section creation, Lead-to-Order conversion, multi-vendor allocation, 360° Cockpit data, revisions, soft delete (`is_deleted=True`), `lock_order()` row locking |
| **Status & Aggregation** | `OMSStatusEngine` (`services/oms/status_engine.py`) | Authoritative `VALID_MASTER_TRANSITIONS`, child-to-parent quantity aggregation (`recalculate_procurement_status`, `recalculate_delivery_status`, `recalculate_fitting_status`), `synchronize_order_master_status()` |
| **Procurement & QC** | `ProcurementService` (`services/oms/procurement_service.py`) | Purchase Orders (`PO-YYYY-NNNNN`), Consignments (`CON-YYYY-NNNNN`), Arrival QC (`accepted + damaged + rejected <= shipped` invariant) |
| **Delivery & Fitting** | `DeliveryService` (`services/oms/delivery_service.py`) | Customer Delivery Challans (`DEL-YYYY-NNNNN`), Dispatch/POD confirmation, Site Fitting Visits (`FIT-YYYY-NNNNN`) & installation completion |
| **Financial Reconciliation** | `FinancialReconciliationService` (`services/oms/financial_reconciliation_service.py`) | Customer payment allocation, 3-way matched Vendor Bills, Vendor Payments, Gross Margin & Operating Cash Margin calculation |
| **Private Documents** | `OMSDocumentService` (`services/oms/document_service.py`) | Extension/MIME validation, 15 MB file & 500 MB org quota checks, `os.path.commonpath()` traversal protection, private tenant upload dir (`var/uploads/order_docs`) |
| **Stakeholder Alerts** | `OMSNotificationService` (`services/oms/notification_service.py`) | Directly-involved stakeholder scoping (`created_by_id`, `assigned_to_id`, technicians, PO owners, delivery owners), 15-min deduplication, overdue order scan (`is_deleted=False` guarded) |
| **Reporting & Exports** | `OMSReportingService` & `OMSExportService` (`services/oms/reporting_service.py`, `export_service.py`) | Executive cockpit KPIs, overdue tracking list, multi-filter CSV/Excel exports, `fpdf2` Order Summary PDFs |
| **Domain Exceptions** | `OMSError` Hierarchy (`services/oms/exceptions.py`) | `OMSValidationError`, `OMSTransitionError`, `OMSInvariantError`, `OMSTenantIsolationError` |

<details>
<summary><b>🔗 Complete OMS HTTP & JSON API Route Matrix (<code>routes/orders.py</code> — Blueprint Prefix <code>/orders</code>)</b></summary>

| Category | Method & Route | Purpose |
| :--- | :--- | :--- |
| **Dashboard & Views** | `GET /orders/` · `GET /orders/dashboard` · `GET /orders/overdue` · `GET /orders/<id>` | Order Tracking Dashboard (with 3-dot Quick Edit/Status/Delete), Analytics Cockpit, Overdue Tracker, 360° Order Profile |
| **Order Creation & Pickers** | `GET /orders/new` · `POST /orders/` · `POST /orders/api/leads/<id>/confirm-to-order` | 7-Section Master Order Creation (multi-doc upload, vendor PIs, inline challan) & Lead-to-Order 1-click conversion |
| **Inline Search & Create** | `GET/POST /orders/api/leads/...` · `GET/POST /orders/api/customers/...` · `GET/POST /orders/api/vendors/...` | Async Lead, Customer & Vendor search/fetch and inline modal creation inside Order Studio |
| **Lifecycle, Edit & Delete** | `POST /orders/<id>/status` · `POST /orders/<id>/update-box` · `POST /orders/<id>/delete` · `POST /orders/<id>/close` · `POST /orders/<id>/revisions` | Validated state transitions, box-wise 360° & Quick Edit updates, soft delete to Trash, exceptional closure, immutable revision snapshots |
| **Procurement & QC** | `POST /orders/<id>/items/<item_id>/allocate` · `POST /orders/<id>/procurements` · `POST /orders/<id>/consignments` · `POST /orders/<id>/consignments/<cons_id>/qc` | Vendor split allocation, PO issuance, consignment dispatch & arrival QC verification |
| **Delivery & Installation** | `POST /orders/<id>/deliveries` · `POST /orders/<id>/deliveries/<delv_id>/confirm` · `POST /orders/<id>/upload-delivery-challan` · `POST /orders/<id>/deliveries/<delv_id>/delete` · `POST /orders/<id>/fitting-visits` · `POST /orders/<id>/fitting-visits/<visit_id>/complete` | Delivery challan lifecycle, inline challan/POD uploads, fitting visit scheduling & client sign-off |
| **Financials** | `POST /orders/<id>/payments/allocate` · `POST /orders/<id>/vendor-bills` · `POST /orders/<id>/vendor-payments` · `GET /orders/<id>/financials` | Customer AR allocation, 3-way matched Vendor Bills, Vendor AP payouts & live margin reconciliation |
| **Documents & Exports** | `POST /orders/<id>/documents/upload` · `GET /orders/<id>/documents/<doc_id>/preview` · `GET /orders/<id>/documents/<doc_id>/download` · `POST /orders/<id>/documents/<doc_id>/delete` · `POST /orders/<id>/vendor-proforma-invoice` · `GET /orders/export/csv` · `GET /orders/export/excel` · `GET /orders/<id>/pdf` | Secure private vault document upload/preview/download/delete, vendor PI sync, CSV/Excel/PDF exports |

</details>

---

## 🔥 Comprehensive Core Enterprise Modules

### Module 1: 🤖 Private AI Copilot & Natural Language Query Engine
GlassEntials incorporates a state-of-the-art **air-gapped AI Copilot** designed to deliver instant operational intelligence without exposing proprietary corporate data to public APIs.
- **Local Neural Processing**: Seamlessly bridges with locally hosted **Ollama** backends (`mistral`, `llama3`, `deepseek`, `qwen`). No third-party data transmission.
- **Intelligent Query Classification**: Dissects natural language inputs into structured SQL queries for CRM data, vector lookups for indexed contracts/blueprints, or executive summaries.
- **Role-Aware Context Building**: Injects multi-tenant parameters and role permissions so users can only extract insights they are explicitly authorized to view.
- **Document Chunking & Vector Search**: Indexes specification sheets, CAD notes, and PDF contracts using `sentence-transformers` for instant clause retrieval.

### Module 2: 🏢 Multi-Tenant SaaS Subscriptions & Quota Management
Built from the ground up as a turnkey commercial enterprise SaaS platform.
- **Rigorous Tenant Partitioning**: Every database record is tethered to a unique `organization_id`. System-level interceptors prevent cross-tenant data traversal.
- **Subscription Lifecycle & Quotas**: Manage custom subscription plans featuring hard seat counts, quotation limits, storage volume caps, and feature toggles.
- **Automated Billing via PhonePe UPI AutoPay**: Turnkey integration handling plan upgrades, payment verification, recurring renewals, and automated tax invoicing.
- **Self-Serve Onboarding**: Automated organization initialization wizard configuring corporate metadata, user roles, initial branches, and custom quotation styling.

### Module 3: 🎯 Omnichannel Lead Management & Deal Pipeline
Maximize sales throughput with an advanced conversion pipeline engineered for architectural glass projects.
- **Omnichannel Ingestion**: Automatically aggregate leads from digital advertising, showroom walk-ins, phone logs, and bulk CSV imports.
- **Dynamic Sales Funnel**: Manage deal progression through customizable stages (*New*, *Contacted*, *Survey Scheduled*, *Quotation Sent*, *Negotiation*, *Won/Lost*).
- **Intelligent Representative Balancing**: Assign leads based on staff capacity, regional focus, or deal size, complete with automated follow-up SLA reminders.
- **Instant Search & Deep Filtering**: Search across client names, contact numbers, emails, and statuses in real time.

### Module 4: 🤝 Client 360° Directory & Compliance Vault
A comprehensive single-pane repository for managing enterprise client relationships.
- **Unified Client Dossier**: Complete historical view encompassing quotations, active project sites, billing ledgers, and site visit logs.
- **Statutory GSTIN Validation**: Algorithmic validation ensuring customer Tax Identification Numbers adhere to statutory standards.
- **Compliance & Agreement Vault**: Securely archive site measurement sheets, architectural CAD drawings, tax exemptions, and completion sign-offs.
- **High-Performance Data Portability**: Streamlined bulk ingestion engine with error validation, plus 1-click export to CSV, Excel, and PDF.

### Module 5: 🏬 B2B Corporate Clients & Multi-City Branches
Engineered specifically for complex corporate relationships with developers, contractors, and hotel chains.
- **Parent-Child Corporate Trees**: Map corporate headquarters to regional branches, construction sites, and local franchises.
- **Regional Coverage Mapping**: Assign dedicated points of contact and sales engineers to specific metropolitan zones.
- **Stakeholder Registry**: Maintain an organizational directory of Project Directors, Site Engineers, and Billing Officers with direct communication links.

### Module 6: 📜 Precision Quotation & Glass Fabrication Studio
The signature capability of GlassEntials — a specialized calculation engine built for glass processing and installation.
- **Architectural Glass Pricing Formulas**: Dynamic calculation handling area (sqft/sqm), glass thickness (4mm through 19mm), toughening, double-glazing (DGU), laminated security glass, frosted finishes, and edge polish.
- **Dynamic Hardware Bundling**: Calculate custom fittings, spider brackets, patch fittings, floor springs, shower hinges, and architectural railings.
- **Terms & Legal Library**: Pre-built, customizable repository of payment milestones, fabrication tolerances, delivery timelines, and breakage insurance clauses.
- **Audit-Proof Revisions & Digital Signatures**: Manage version histories (`REV-01`, `REV-02`) with integrated cryptographic representative signatures and luxury PDF generation.

### Module 7: 📦 Industrial Catalog & Dimensional Matrix
Complete SKU and materials cataloging designed for glass and fabrication hardware.
- **Multi-Level Categorization**: Organize products across Raw Float Sheets, Processed Glass, Hardware Fittings, Aluminum Profiles, and Consumables.
- **Multi-Dimensional Units of Measurement (UoM)**: Full native support for Sq. Feet, Sq. Meters, Running Feet, Metric Tons, Boxes, and Individual Units.
- **HSN / SAC Code Taxonomy**: Pre-configured HSN codes guaranteeing instant accuracy on all outbound tax invoices.

### Module 8: 🏗️ Project Management & Site Engineering
Connect commercial promises with physical shop-floor and on-site realities.
- **Fabrication Milestones**: Track progress across *Site Survey*, *CAD Drafting*, *Glass Cutting*, *Toughening & Laminating*, *Dispatch*, and *On-Site Glazing*.
- **Field Crew Delegation**: Assign site supervisors, glaziers, and safety managers with performance logs and accountability tracking.
- **Budget vs. Actual Variance**: Continuous tracking comparing quoted estimates with real-world material consumption, labor hours, and sub-contractor costs.
- **Engineering Vault**: Dedicated repository for structural wind-load certificates, CAD drawings, site images, and client snag list approvals.

### Module 9: 💰 Financials, Payments, Invoicing & GST Engine
End-to-end statutory Indian financial accounting and receivables management.
- **GST Tax Invoices & Proformas**: Generate compliant tax invoices with automated split calculation for CGST, SGST, and IGST based on place of supply.
- **Milestone Payment Tracking**: Track advance bookings, fabrication installments, delivery balances, and retention funds with sequential numbering (`PAY-XXXXX`).
- **Payment Instrument Tracking**: Log NEFT, RTGS, IMPS, UPI, Cheques, and Cash with clearance tracking and bank transaction reference reconciliation.
- **GSTR-1 & GSTR-3B Reporting**: Built-in tax engine generating comprehensive monthly and annual GST summaries ready for direct accountant export.

### Module 10: 🏷️ Corporate Expense & Reimbursement Workflow
Maintain strict control over site outlays, operational travel, and procurement expenses.
- **Expense Categorization**: Site travel, tooling, client hospitality, logistical haulage, and machinery maintenance.
- **Multi-Stage Approval Hierarchy**: Role-restricted approval pipelines (*Pending*, *Approved*, *Rejected*, *Reimbursed*).
- **Digital Receipt Capture**: Built-in receipt viewer preventing unauthorized or unverified corporate expense claims.

### Module 11: 🚚 Supply Chain & Vendor Hub
Centralized procurement management for raw glass floats, interlayers, and hardware suppliers.
- **Vendor Due Diligence**: Store vendor banking profiles, MSME certificates, GSTIN registrations, and verification statuses.
- **Credit Terms & Schedules**: Enforce credit cycles (Net 15, Net 30, Net 60, Advance) to safeguard corporate liquidity.
- **Procurement Activity Trail**: Log price quotations, purchase orders, and supplier delivery performance metrics.

### Module 12: 📞 Android Mobile Telephony Sync Gateway
Direct integration between executive cellular activity and CRM client timelines.
- **Android Companion Sync Service**: Background service logging outgoing, incoming, and missed calls directly to the platform.
- **Cryptographic Device Pairing**: Handshake authentication using SHA-256 hashed Bearer tokens with instant remote revocation.
- **Intelligent Number Normalization**: Automatic formatting of Indian phone numbers (`+91`), instantly matching incoming calls to existing customer profiles.
- **Automated Call Outcomes**: Tag call outcomes (*Connected*, *Site Visit Agreed*, *Busy*, *Call Back Later*) and trigger automated follow-up calendar tasks.

### Module 13: 💬 Internal Workspace Chat & Real-Time Comms
High-performance internal communication keeping sensitive company chatter within corporate boundaries.
- **Instant WebSockets Grid**: Powered by `Flask-SocketIO` and `eventlet` for sub-second, bidirectional messaging.
- **Channel Architecture**: 1-on-1 direct employee messaging, project coordination channels, and broadcast feeds.
- **Media & Document Dispatch**: Securely exchange site measurements, CAD drawings, and quotation drafts inline.
- **Strict Tenant Separation**: Cryptographically isolated rooms guarantee that messages never cross organization boundaries.

### Module 14: 👑 Sovereign Super Admin Governance Control Plane
Master command center (`/admin`) for platform operators and SaaS system administrators.
- **Isolated Control Plane**: Completely decoupled from standard tenant routes with dedicated URL schemes and independent authentication guards.
- **Two-Factor Cryptographic OTP**: 6-digit email-dispatched one-time password required on every admin session initialization.
- **Fleet-Wide Telemetry**: Real-time dashboards monitoring total active tenants, MRR (Monthly Recurring Revenue), active subscriptions, and server load.
- **Tenant Lifecycle Governance**: Provision new enterprise accounts, suspend delinquent organizations, adjust quotas, and inspect cross-tenant audit trails.

### Module 15: 🗄️ Enterprise Trash Station & Universal Audit Logs
Safeguard operational integrity with universal soft deletion and immutable audit trails.
- **Universal Soft-Delete Engine**: Data is never deleted with raw `DELETE` SQL commands; records across **Customers, Leads, Contacts, Projects, Tasks, and Orders (`OrderMaster`)** are tagged with an `is_deleted` flag.
- **Central Recovery Station (`/workplace/trash`)**: Centralized trash manager featuring module pill tabs with live counts, search, initial-avatar actor attribution, 1-click restore (with `OrderStatusHistory` restore logging for Orders), and a dependency scanner (`DependencyRegistry`) performing leaf-to-parent permanent purges safely across `RESTRICT` foreign keys.
- **Granular Audit Ledger**: Every update, status transition, creation, and soft deletion records the actor, timestamp, and immutable snapshot (`OrderStatusHistory`, `OrderRevision`, `ActivityLog`).

### Module 16: 📋 Enterprise Order Management System (OMS)
Full-lifecycle commercial, procurement, logistics, installation, and margin control platform engineered specifically for multi-vendor glass manufacturing and site glazing.
- **7-Section Order Creation Studio (`/orders/new`)**: Capture Lead/Customer identity (with inline creation), multi-vendor allocations, product/dimension line items, commercial terms (GST, freight, discounts, advance), transit/delivery challans, site installation schedules, and multi-document uploads (`order_documents` & per-vendor Proforma Invoices).
- **Order Tracking Dashboard & 360° Cockpit (`/orders/`, `/orders/<id>`)**: Filterable operational dashboard with live KPI strip, scope tabs, and **3-dot card actions** (*Edit Order*, *Change Status*, *Soft Delete* to Trash).
- **Authoritative Status & Aggregation Engine**: 13-state `MasterOrderStatus` machine harmonized with child-to-parent quantity aggregation across Purchase Orders (`PO-YYYY-NNNNN`), Consignments (`CON-YYYY-NNNNN`), Arrival QC, Deliveries (`DEL-YYYY-NNNNN`), and Fitting Visits (`FIT-YYYY-NNNNN`).
- **3-Way Financial Reconciliation & Margin Tracking**: Reconciles customer payment allocations against arrival-QC-validated vendor bills (`VendorBill`, `VendorPayment`) to compute real-time gross margin and operating cash margin.
- **Private Document Vault & Stakeholder Alerts**: Stores sensitive order documents outside the public web root (`var/uploads/order_docs/org_<id>`) with `os.path.commonpath()` traversal protection, and sends de-duplicated notifications strictly to directly involved order stakeholders.

---

## 🛡️ Zero-Trust Security, Compliance & Data Isolation

```mermaid
flowchart LR
    subgraph IngressProtection["Ingress & Edge Defense"]
        TalismanCSP["Strict Content Security Policy\n(Flask-Talisman)"]
        HSTS["HTTP Strict Transport Security\n(HSTS Preload Ready)"]
        RedisLimiter["Redis Distributed Rate Limiter\n(Brute-Force Shield)"]
        CSRF["Flask-WTF CSRF Token\n(Synchronizer Token Pattern)"]
    end

    subgraph AuthSecurity["Authentication & Identity Guard"]
        Argon2["Argon2-cffi Password Hashing\n(OWASP Recommended)"]
        OAuth["Google OAuth 2.0 &\nMicrosoft Azure AD SSO"]
        SessionGuard["HttpOnly + SameSite=Lax\nSecure Session Cookies"]
        SuperOTP["2-Factor Email OTP\n(Super Admin Portal)"]
    end

    subgraph TenantIsolation["Data & Tenant Boundary"]
        TenantDecorator["@tenant_record_id Decorator\n(Strict Cross-Tenant Guard)"]
        RBAC["Granular UserRole Matrix\n(Admin, Manager, Staff, Glazier)"]
        AuditLogging["Immutable Audit Trail\n(Actor, IP, Timestamp, Diff)"]
    end

    IngressProtection --> AuthSecurity --> TenantIsolation
```

1. **Argon2-cffi Password Hashing**: Winner of the Password Hashing Competition; delivers high resistance to GPU/ASIC brute-force cracking.
2. **Enterprise Single Sign-On (SSO)**: Built-in OAuth 2.0 connectors for Google Workspace and Microsoft Entra ID (Azure AD).
3. **Session & CSRF Protection**: Every session is protected with `HttpOnly`, `SameSite=Lax`, secure cookie flags, and unique CSRF tokens.
4. **Tenant Scoping Decorators**: Controllers utilize the `@tenant_record_id` and `@require_roles` decorators to verify that accessed resource IDs strictly belong to `current_user.organization_id`.
5. **AWS Secrets Manager Integration**: Production deployments support runtime credential retrieval directly from AWS Secrets Manager, eliminating plain-text secrets in the filesystem.

---

## 📊 Enterprise Data Model & Entity Relationship (ERD)

The GlassEntials relational core spans **over 100 domain models and enumerations**, structured around strict multi-tenant isolation.

```mermaid
erDiagram
    ORGANIZATION ||--o{ USER : employs
    ORGANIZATION ||--o{ EMPLOYEE : manages
    ORGANIZATION ||--o{ LEAD : owns
    ORGANIZATION ||--o{ CUSTOMER : services
    ORGANIZATION ||--o{ PROJECT : executes
    ORGANIZATION ||--o{ ORDER_MASTER : fulfills
    ORGANIZATION ||--o{ QUOTATION : issues
    ORGANIZATION ||--o{ INVOICE : bills
    ORGANIZATION ||--o{ PAYMENT : collects
    ORGANIZATION ||--o{ VENDOR : contracts
    ORGANIZATION ||--o{ PRODUCT : stocks
    ORGANIZATION ||--o{ SAAS_SUBSCRIPTION : subscribes

    USER ||--|| EMPLOYEE : profile
    EMPLOYEE ||--o{ LEAD : assigned_to
    EMPLOYEE ||--o{ PROJECT : supervises
    EMPLOYEE ||--o{ TASK : assigned_to

    LEAD ||--o{ LEAD_ACTIVITY : logs
    LEAD ||--o{ LEAD_FOLLOWUP : schedules
    LEAD ||--o{ QUOTATION : generates
    LEAD ||--o{ ORDER_MASTER : converts_to

    CUSTOMER ||--o{ PROJECT : initiates
    CUSTOMER ||--o{ ORDER_MASTER : places
    CUSTOMER ||--o{ INVOICE : billed
    CUSTOMER ||--o{ CUSTOMER_DOCUMENT : stores

    ORDER_MASTER ||--o{ ORDER_ITEM : contains
    ORDER_MASTER ||--o{ ORDER_VENDOR_PROCUREMENT : sources
    ORDER_MASTER ||--o{ ORDER_DELIVERY : dispatches
    ORDER_MASTER ||--o{ ORDER_FITTING_VISIT : installs
    ORDER_MASTER ||--o{ VENDOR_BILL : settles_ap

    QUOTATION ||--o{ QUOTATION_ITEM : contains
    QUOTATION ||--o{ QUOTATION_TERM_LINK : enforces
    QUOTATION ||--o{ QUOTATION_ATTACHMENT : includes
    QUOTATION ||--o{ INVOICE : converts_to

    INVOICE ||--o{ INVOICE_ITEM : details
    INVOICE ||--o{ PAYMENT : settles

    PROJECT ||--o{ TASK : breaks_down
    PROJECT ||--o{ EXPENSE : incurs

    CALL_DEVICE ||--o{ CALL_LOG : synchronizes
    EMPLOYEE ||--o{ CALL_DEVICE : pairs

    CONVERSATION ||--o{ CONVERSATION_MEMBER : includes
    CONVERSATION ||--o{ MESSAGE : contains
```

---

## ⚙️ High-Throughput Technology Stack Specs

| Architectural Layer | Core Technologies & Runtime Specs | Purpose & Enterprise Role |
|---|---|---|
| **Core Application Runtime** | **Python 3.13** & **Flask 3.0.3** | High-performance asynchronous WSGI server core |
| **Real-Time WebSockets Engine** | **Flask-SocketIO 5.3.6** & **eventlet 0.33.3** | Bidirectional low-latency event delivery & live chat |
| **Relational Database Tier** | **MySQL 8.0+** & **SQLAlchemy 2.0.31** | Acid-compliant enterprise multi-tenant data storage |
| **Database Migrations** | **Alembic** & **Flask-Migrate 4.0.7** | Zero-downtime schema evolution and version tracking |
| **Distributed Cache & Queuing** | **Redis 5.0.4** & **redis-py** | Socket.IO message broadcasting & distributed rate limiting |
| **Cryptography & Security** | **argon2-cffi 23.1.0** & **Flask-Talisman 1.1.0** | OWASP-grade password hashing, CSP & HSTS security |
| **Local AI & Semantic RAG** | **Ollama** (Mistral/LLaMA3), **sentence-transformers 3.3.1** | Air-gapped AI Copilot, vector search & document indexing |
| **Financial & Export Processing**| **Pandas 2.2.2**, **openpyxl 3.1.2**, **fpdf2 2.7.9** | GSTR Excel generator & luxury quotation PDF engine |
| **Payment Gateway Suite** | **PhonePe V3 AutoPay** Gateway & Secure Webhooks | Automated multi-tier SaaS billing & transaction validation |
| **Cloud Infrastructure Connect** | **Boto3 1.34.0** (AWS Secrets Manager & S3) | Production secret rotation & encrypted document storage |
| **Custom UI Design System** | **Handcrafted Glassmorphic Vanilla CSS & ES6+** | Proprietary luxury dark theme UI (Zero bulky bloatware) |

---

## 📂 Codebase Organization & Topology

```
CRM-GlassEntials/
│
├── ai/                              # 🧠 AI Copilot RAG & Intelligence Core
│   ├── ai_service.py                # Top-level AI orchestration service
│   ├── context_builder.py           # Database context and prompt synthesis
│   ├── crm_query.py                 # Structured semantic DB query engine
│   ├── document_indexer.py          # Document parsing, chunking & indexing
│   ├── embeddings.py                # Vector embedding generation (sentence-transformers)
│   ├── llm_provider.py              # Local Ollama / LLM abstraction layer
│   ├── query_router.py              # Intent classification (CRM vs Doc vs Chat)
│   └── vector_store.py              # In-memory / persistent vector index
│
├── routes/                          # 🌐 Modular Blueprint Controllers
│   ├── accounts.py                  # Invoicing, proformas, accounting summaries
│   ├── ai_chat.py                   # AI Copilot interactive chat endpoints
│   ├── api.py                       # REST API (notifications, GST checks, autocompletes)
│   ├── auth.py                      # Multi-tenant registration, Argon2 login, sessions
│   ├── call_logger.py               # Call telemetry dashboard & device manager
│   ├── call_logger_api.py           # Android companion app REST API
│   ├── contacts.py                  # Contact records management
│   ├── customers.py                 # Customer 360 directory & file vaults
│   ├── documents.py                 # Central corporate file manager
│   ├── employees.py                 # Employee roster, roles & permission mapping
│   ├── expenses.py                  # Corporate expense approvals & reimbursement
│   ├── google_auth.py               # Google OAuth 2.0 SSO flow
│   ├── gst_reports.py               # Indian GST summary & export engine
│   ├── leads.py                     # Lead capture, pipeline & conversion
│   ├── messages.py                  # Socket.IO real-time internal messaging
│   ├── microsoft_auth.py            # Azure AD (Microsoft Entra ID) SSO flow
│   ├── orders.py                    # Enterprise OMS routes (Dashboard, 360° Cockpit, PO/QC, Delivery, Financials)
│   ├── org.py                       # Organization profile, branding & settings
│   ├── org_customers.py             # Corporate B2B accounts & branch networks
│   ├── password_reset.py            # Secure token-based password recovery
│   ├── payments.py                  # Payment entries, receipts, reconciliation
│   ├── products.py                  # Inventory catalog, UoM & pricing rules
│   ├── projects.py                  # Architectural project milestones & operations
│   ├── quotations.py                # Glass fabrication estimation & PDF generator
│   ├── quotation_settings.py        # Terms library, custom fields & tax rules
│   ├── saas.py                      # SaaS subscription checkout & PhonePe UPI AutoPay webhooks
│   ├── tasks.py                     # Employee tasks, follow-up scheduler & daily logs
│   ├── trash.py                     # Centralized soft-delete recovery station
│   └── vendors.py                   # Supplier management & procurement tracking
│
├── super_admin/                     # 👑 Platform Fleet Governance Plane
│   ├── auth.py                      # Super Admin login & 2FA OTP verification
│   ├── decorators.py                # Route guard decorators
│   ├── routes.py                    # Fleet telemetry, tenant onboarding & controls
│   └── templates/                   # Dedicated Super Admin UI views
│
├── services/                        # ⚙️ Reusable Business Logic Services
│   ├── oms/                         # 📦 Order Management System Domain Engines
│   │   ├── delivery_service.py      # Delivery challans, POD confirmation & fitting visits
│   │   ├── document_service.py      # Private tenant upload vault & path-traversal guard
│   │   ├── exceptions.py            # Domain exception hierarchy (OMSValidationError, etc.)
│   │   ├── export_service.py        # Multi-filter CSV/Excel exports & PDF order summary
│   │   ├── financial_reconciliation_service.py # Customer AR, 3-way matched Vendor AP & margin calc
│   │   ├── notification_service.py  # Stakeholder-scoped alerts, deduplication & overdue scan
│   │   ├── order_master_service.py  # Master order CRUD, Lead conversion, 360° Cockpit, soft delete
│   │   ├── procurement_service.py   # Purchase Orders, consignments & arrival QC inspection
│   │   ├── reporting_service.py     # Executive cockpit KPIs & overdue metrics
│   │   └── status_engine.py         # State machine & child-to-parent status aggregation
│   ├── gst_export_service.py        # Excel/CSV GSTR calculation engine
│   ├── oauth_service.py             # Social auth token resolution
│   └── org_limits.py                # Tenant quota enforcement
│
├── utils/                           # 🛡️ Utilities, Helpers & Security Guards
│   ├── activity.py                  # Enterprise activity logging & diff tracking
│   ├── email_service.py             # Transactional HTML email sender
│   ├── gst.py                       # GSTIN algorithm verification
│   ├── number_words.py              # Currency to words converter (Indian numbering)
│   ├── quotation_pdf.py             # High-precision fpdf2 PDF canvas engine
│   ├── security.py                  # RBAC decorators & path validation
│   ├── tenant.py                    # Multi-tenant context helpers
│   ├── timezone.py                  # Indian Standard Time (IST) localization
│   └── trash.py                     # Universal model soft-delete & restore engine
│
├── static/                          # 🎨 Handcrafted Luxury Design System
│   ├── css/                         # Custom Glassmorphic styles (home.css, etc.)
│   ├── js/                          # Client-side reactivity, debounce search & UI scripts
│   └── img/                         # Brand identity, icons & default assets
│
├── templates/                       # 🖥️ Jinja2 Enterprise UI Templates
│   ├── accounts/                    # Invoices, balance sheets, GST reports
│   ├── call_logger/                 # Telephony views & device pairing
│   ├── customer/                    # Customer profiles & document tabs
│   ├── home/                        # Executive dashboard & marketing landing
│   ├── leads/                       # Sales pipeline, kanban & detail views
│   ├── messages/                    # Socket.IO chat windows & direct channels
│   ├── orders/                      # OMS 7-section creator, Tracking Dashboard, Analytics Cockpit & 360° Profile
│   ├── org_customers/               # Enterprise B2B client trees & branches
│   ├── projects/                    # Project trackers & milestone boards
│   ├── tasks/                       # Task lists, follow-ups & daily reports
│   ├── trash/                       # Central trash recovery station
│   └── vendors/                     # Supplier management views
│
├── app.py                           # 🚀 Application factory, socket initialization
├── config.py                        # Centralized environment & AWS config
├── model.py                         # 🗄️ 100+ Enterprise SQLAlchemy Domain Models
├── requirements.txt                 # Frozen production dependency list
└── README.md                        # Master Technical Documentation
```

---

## 🗺️ Future Architectural Roadmap

- [x] **Phase 1: Multi-Tenant Foundation & RBAC Isolation**
- [x] **Phase 2: Architectural Glass Fabrication Estimation Studio**
- [x] **Phase 3: Automated Indian GST Accounting & GSTR-1/3B Compliance Engine**
- [x] **Phase 4: SaaS Subscription Engine & PhonePe UPI AutoPay Gateway**
- [x] **Phase 5: Android Mobile Hardware Telephony Sync Gateway**
- [x] **Phase 6: Real-Time Bidirectional WebSockets Messaging Grid**
- [x] **Phase 7: Air-Gapped Local Vector AI Copilot (Ollama + RAG)**
- [x] **Phase 8: Enterprise Order Management System (OMS) & 3-Way Financial Reconciliation**
- [ ] **Phase 9: WhatsApp Cloud API Integration** (Automated quotation delivery and payment reminders)
- [ ] **Phase 10: Barcode & QR Code Inventory Scanning** (Warehouse dispatch and site delivery verification)
- [ ] **Phase 11: Native Flutter Mobile Application** (Unified iOS and Android executive suite)

---

## 📄 Governance, Copyright & Trademarks

This codebase, technical architecture, UI design system, and documentation are proprietary and confidential.

- **Platform**: GlassEntials Cloud ERP & CRM Suite
- **Architect & Principal Engineer**: Ratandeep
- **Copyright**: © GlassEntials Enterprise Solutions. All rights reserved.
- **Usage Notice**: Unauthorized duplication, decompilation, distribution, or public hosting of this software without explicit commercial licensing is strictly prohibited.

---

<p align="center">
  <em>"In the glass enterprise, every millimeter counts, and every shard of data matters."</em><br>
  <strong>GlassEntials CRM & ERP — Built for Precision. Scaled for Industry.</strong>
</p>
