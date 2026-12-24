import hashlib

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from identity.models import Skill


SKILL_GROUPS = """
# 01 Software Development
Python|Java|JavaScript|TypeScript|C#
C++|C|Go|Rust|PHP
Ruby|Swift|Kotlin|Dart|Scala
R|MATLAB|Perl|Shell Scripting|Bash
PowerShell|Object-Oriented Programming|Functional Programming|Data Structures|Algorithms
Software Architecture|Software Design Patterns|Clean Code|Code Review|Refactoring
Unit Testing|Integration Testing|Regression Testing|Test Automation|Debugging
API Development|REST API|GraphQL|Microservices|Distributed Systems
Git|GitHub|GitLab|Agile Development|Scrum
Software Documentation|Database Design|SQL|NoSQL|System Design

# 02 Web Development
HTML|CSS|React|Next.js|Angular
Vue.js|Svelte|jQuery|Bootstrap|Tailwind CSS
Sass|Less|Responsive Web Design|Web Accessibility|Frontend Development
Backend Development|Full Stack Development|Django|Flask|FastAPI
Laravel|Symfony|ASP.NET|Spring Boot|Node.js
Express.js|NestJS|Nuxt.js|Gatsby|WordPress
Shopify Development|WooCommerce|Drupal|Webflow|Content Management
Progressive Web Applications|Web Components|Redux|State Management|Webpack
Vite|Babel|Web Performance Optimization|Search Engine Optimization|Technical SEO
Browser Compatibility|Web Security|WebSockets|Server-Side Rendering|Static Site Generation

# 03 Mobile Development and Cloud Computing
Android Development|iOS Development|Flutter|React Native|Xamarin
Ionic|Mobile UI Development|Mobile App Testing|Mobile App Deployment|Firebase
Supabase|AWS|Microsoft Azure|Google Cloud Platform|Cloud Architecture
Cloud Security|Cloud Migration|Cloud Monitoring|Serverless Computing|AWS Lambda
Docker|Kubernetes|Terraform|Ansible|Jenkins
CI/CD|DevOps|Site Reliability Engineering|Linux Administration|Windows Server
Ubuntu|Nginx|Apache HTTP Server|Load Balancing|Containerization
Virtualization|VMware|Hyper-V|OpenStack|Cloud Storage
Cloud Networking|Infrastructure as Code|Prometheus|Grafana|Elasticsearch
Apache Kafka|RabbitMQ|Redis|MySQL|PostgreSQL

# 04 Data Science and Artificial Intelligence
Data Analysis|Data Visualization|Machine Learning|Deep Learning|Artificial Intelligence
Generative AI|Natural Language Processing|Computer Vision|Reinforcement Learning|Neural Networks
Prompt Engineering|Large Language Models|TensorFlow|PyTorch|Scikit-learn
Pandas|NumPy|Jupyter Notebook|Apache Spark|Hadoop
Big Data Analytics|Data Mining|Data Engineering|Data Warehousing|ETL
Data Cleaning|Data Modeling|Statistical Analysis|Predictive Modeling|Time Series Analysis
Business Intelligence|Power BI|Tableau|Looker Studio|Qlik Sense
Microsoft Power Query|Data Storytelling|A/B Testing|Experiment Design|MLOps
Model Evaluation|Feature Engineering|Image Recognition|Speech Recognition|Recommendation Systems
Robotic Process Automation|OCR|Data Labeling|AI Ethics|AI Governance

# 05 Cybersecurity and Networking
Cybersecurity|Ethical Hacking|Penetration Testing|Vulnerability Assessment|Network Security
Information Security|Application Security|Cloud Threat Detection|Malware Analysis|Digital Forensics
Incident Response|Threat Intelligence|Risk Assessment|Security Auditing|Compliance Management
ISO 27001|SOC Operations|SIEM|Identity and Access Management|Multi-Factor Authentication
Encryption|Cryptography|PKI|SSL/TLS|Firewall Management
VPN Configuration|DNS Management|DHCP|TCP/IP|Network Troubleshooting
Cisco Networking|Routing and Switching|Wireless Networking|Network Monitoring|Network Architecture
Wireshark|Nmap|Burp Suite|Metasploit|Kali Linux
OWASP|Security Awareness Training|Backup and Recovery|Disaster Recovery|Endpoint Security
Zero Trust Security|Phishing Prevention|Email Security|Database Security|IoT Security

# 06 Engineering and Electronics
Mechanical Engineering|Electrical Engineering|Civil Engineering|Industrial Engineering|Chemical Engineering
Electronics Engineering|Mechatronics|Robotics|Automation Engineering|Control Systems
PLC Programming|SCADA|HMI Development|Embedded Systems|Arduino
Raspberry Pi|PCB Design|Circuit Design|Microcontroller Programming|FPGA Development
VHDL|Verilog|SolidWorks|AutoCAD|CATIA
Siemens NX|Fusion 360|ANSYS|Finite Element Analysis|Computational Fluid Dynamics
Thermodynamics|Fluid Mechanics|Heat Transfer|Structural Analysis|Mechanical Design
Electrical Wiring|Motor Control|Power Electronics|Renewable Energy|Solar Energy Systems
HVAC Engineering|Instrumentation|Sensor Integration|Technical Drawing|3D Modeling
Prototyping|Product Engineering|Reverse Engineering|Engineering Calculations|Equipment Maintenance

# 07 Garments and Textile
Garment Manufacturing|Textile Engineering|Fashion Design|Apparel Merchandising|Garment Merchandising
Fabric Sourcing|Yarn Sourcing|Trims Sourcing|Garment Costing|Fabric Consumption
Garment Production Planning|Line Balancing|Garment Sewing|Industrial Sewing|Pattern Making
Pattern Grading|Marker Making|CAD Pattern Design|Gerber AccuMark|Lectra
CLO 3D|Sample Development|Tech Pack Development|Garment Fitting|Fit Analysis
Fabric Inspection|Fabric Testing|GSM Measurement|Color Matching|Shade Band Management
Garment Cutting|Spreading|Cutting Room Management|Embroidery|Screen Printing
Sublimation Printing|Digital Textile Printing|Garment Washing|Denim Washing|Textile Dyeing
Knitting|Weaving|Spinning|Finishing|Ironing and Pressing
Garment Packing|Polybag Management|Garment Measurement|AQL Inspection|Inline Inspection
Final Inspection|Garment Defect Analysis|Buyer Communication|Textile Sustainability|Garment Compliance

# 08 Manufacturing and Quality Management
Quality Control|Quality Assurance|Quality Management|Quality Planning|Quality Auditing
ISO 9001|Total Quality Management|Six Sigma|Lean Manufacturing|5S Methodology
Kaizen|Root Cause Analysis|Corrective Action|Preventive Action|CAPA Management
FMEA|Statistical Process Control|Process Capability Analysis|Control Plan Development|Production Management
Manufacturing Operations|Assembly Line Management|Industrial Safety|Occupational Health and Safety|Work Study
Time and Motion Study|Standard Minute Value Calculation|Capacity Planning|Production Scheduling|Production Efficiency
Overall Equipment Effectiveness|Machine Maintenance|Preventive Maintenance|Predictive Maintenance|Inventory Management
Material Requirements Planning|ERP Operations|SAP ERP|Oracle ERP|Odoo
Microsoft Dynamics|Bill of Materials Management|Work Instruction Development|SOP Development|Document Control
Supplier Quality Management|Vendor Auditing|Incoming Quality Inspection|Process Inspection|Product Testing
Measurement System Analysis|Calibration Management|Nonconformance Management|Continuous Improvement|Waste Reduction

# 09 Business and Management
Business Management|Strategic Planning|Business Development|Business Analysis|Business Modeling
Entrepreneurship|Startup Management|Project Management|Program Management|Portfolio Management
Product Management|Product Ownership|Operations Management|Change Management|Organizational Development
Human Resource Management|Talent Acquisition|Recruitment|Employee Onboarding|Performance Management
Compensation and Benefits|Payroll Management|Employee Relations|Workforce Planning|Training and Development
Leadership|Team Management|Conflict Resolution|Decision Making|Problem Solving
Negotiation|Stakeholder Management|Customer Relationship Management|Account Management|Client Servicing
Corporate Governance|Business Process Management|Business Process Improvement|SWOT Analysis|Market Research
Competitive Analysis|Feasibility Study|Business Continuity Planning|Contract Management|Procurement Management
Budget Planning|Cost Management|Resource Management|Meeting Management|Business Reporting
Event Management|Facility Management|Office Management|Executive Management|Franchise Management

# 10 Marketing and Sales
Digital Marketing|Social Media Marketing|Content Marketing|Email Marketing|Affiliate Marketing
Influencer Marketing|Video Marketing|Mobile Marketing|Performance Marketing|Growth Marketing
Brand Management|Brand Strategy|Market Positioning|Advertising|Copywriting
Content Strategy|Facebook Marketing|Instagram Marketing|LinkedIn Marketing|TikTok Marketing
YouTube Marketing|Google Ads|Meta Ads|LinkedIn Ads|Google Analytics
Google Tag Manager|Conversion Rate Optimization|Landing Page Optimization|Marketing Automation|Marketing Research
Sales Management|Direct Sales|B2B Sales|B2C Sales|Retail Sales
E-commerce|E-commerce Management|Lead Generation|Lead Qualification|Sales Prospecting
Cold Calling|Telemarketing|Sales Presentation|Sales Negotiation|Sales Forecasting
Sales Pipeline Management|Salesforce|HubSpot|Customer Retention|Customer Service
Merchandise Planning|Pricing Strategy|Trade Marketing|Public Relations|Campaign Management

# 11 Design and Multimedia
Graphic Design|Logo Design|Brand Identity Design|Typography|Color Theory
Layout Design|Adobe Photoshop|Adobe Illustrator|Adobe InDesign|Adobe Lightroom
Adobe After Effects|Adobe Premiere Pro|Adobe XD|Figma|Sketch
Canva|CorelDRAW|UI Design|UX Design|UX Research
Wireframing|Interactive Prototyping|Interaction Design|Design Systems|Information Architecture
Motion Graphics|2D Animation|3D Animation|Blender|Autodesk Maya
3ds Max|Cinema 4D|ZBrush|Character Design|Digital Illustration
Drawing|Painting|Photography|Portrait Photography|Product Photography
Photo Retouching|Video editing|Video Production|Audio Editing|Sound Design
Podcast Production|Storyboarding|Visual Effects|Game Design|Game Development
Unity|Unreal Engine|Interior Design|Packaging Design|Print Design

# 12 Accounting and Finance
Financial Accounting|Management Accounting|Cost Accounting|Bookkeeping|Financial Reporting
Financial Analysis|Financial Modeling|Financial Forecasting|Budgeting|Tax Preparation
Tax Planning|VAT Management|Income Tax Management|Corporate Finance|Investment Analysis
Portfolio Management|Equity Research|Credit Analysis|Risk Management|Treasury Management
Cash Flow Management|Bank Reconciliation|Accounts Payable|Accounts Receivable|Internal Auditing
External Auditing|Forensic Accounting|Financial Compliance|IFRS|GAAP
QuickBooks|Tally|Xero|Zoho Books|Sage Accounting
Microsoft Excel|Advanced Excel|Financial Mathematics|Insurance Management|Actuarial Analysis
Banking Operations|Loan Processing|Microfinance|FinTech|Payment Processing
Blockchain|Cryptocurrency Analysis|Financial Statement Analysis|Business Valuation|Fraud Detection
Expense Management|Capital Budgeting|Asset Management|Fund Management|Wealth Management

# 13 Education and Research
Teaching|Lesson Planning|Curriculum Development|Classroom Management|Online Teaching
Educational Technology|E-learning Development|Instructional Design|Student Assessment|Academic Research
Scientific Research|Research Methodology|Qualitative Research|Quantitative Research|Survey Design
Questionnaire Development|Data Collection|Literature Review|Academic Writing|Research Proposal Writing
Thesis Writing|Dissertation Writing|Technical Writing|Report Writing|Grant Writing
Peer Review|Reference Management|Mendeley|Zotero|EndNote
SPSS|Stata|SAS|RStudio|LaTeX
Tutoring|Mentoring|Career Counseling|Student Counseling|Special Education
Early Childhood Education|Primary Education|Secondary Education|Higher Education|Distance Learning
Training Facilitation|Presentation Design|Workshop Facilitation|Educational Leadership|Academic Administration
Exam Management|Question Paper Development|Learning Management Systems|Moodle|Google Classroom

# 14 Healthcare and Life Sciences
Nursing|Patient Care|First Aid|Basic Life Support|Clinical Research
Medical Laboratory Testing|Phlebotomy|Medical Coding|Medical Billing|Medical Documentation
Healthcare Administration|Hospital Management|Public Health|Epidemiology|Health Education
Nutrition|Dietetics|Food Safety|Food Microbiology|Biotechnology
Molecular Biology|Cell Biology|Biochemistry|Microbiology|Genetics
Immunology|Pharmacology|Pharmacy Operations|Clinical Data Management|Medical Transcription
Radiology Assistance|Ultrasound Assistance|Physiotherapy Assistance|Rehabilitation Support|Mental Health Support
Counseling Skills|Psychology Research|Environmental Health|Occupational Hygiene|Infection Control
Sterilization Techniques|Biomedical Equipment Maintenance|Laboratory Safety|Laboratory Management|Specimen Handling
Quality Control Laboratory|Water Quality Testing|Agricultural Science|Horticulture|Animal Husbandry
Veterinary Assistance|Fish Farming|Poultry Farming|Dairy Management|Organic Farming

# 15 Construction and Real Estate
Construction Management|Site Supervision|Quantity Surveying|Cost Estimation|BOQ Preparation
Land Surveying|Building Information Modeling|Revit|STAAD Pro|ETABS
Primavera P6|Microsoft Project|Construction Scheduling|Construction Safety|Construction Quality Control
Building Construction|Concrete Technology|Reinforced Concrete Design|Steel Structure Design|Foundation Engineering
Geotechnical Engineering|Transportation Engineering|Highway Engineering|Bridge Engineering|Water Resources Engineering
Hydraulic Engineering|Environmental Engineering|Urban Planning|Architectural Design|Landscape Architecture
Building Inspection|Construction Materials Testing|Brick Masonry|Concrete Work|Steel Fabrication
Welding Inspection|Pipe Fitting|Plumbing|Electrical Installation|HVAC Installation
Fire Safety|Fire Alarm Installation|CCTV Installation|Access Control Installation|Painting and Decoration
Tiling|Carpentry|Furniture Design|Real Estate Management|Property Management
Property Valuation|Real Estate Marketing|Land Acquisition|Building Maintenance|Construction Documentation

# 16 Supply Chain and Logistics
Supply Chain Management|Logistics Management|Warehouse Management|Inventory Control|Stock Reconciliation
Demand Planning|Supply Planning|Material Planning|Distribution Management|Transportation Management
Freight Forwarding|Customs Clearance|Import Management|Export Management|International Trade
Shipping Documentation|Letter of Credit Management|Incoterms|HS Code Classification|Container Management
Cargo Handling|Order Fulfillment|Order Processing|Purchase Order Management|Vendor Management
Supplier Sourcing|Global Sourcing|Local Sourcing|Supplier Evaluation|Supplier Negotiation
Strategic Sourcing|Category Management|Warehouse Operations|Stock Taking|Barcode Management
RFID Management|Last Mile Delivery|Route Planning|Fleet Management|Delivery Management
Cold Chain Management|Packaging Engineering|Export Packaging|Reverse Logistics|Returns Management
Distribution Planning|Cross Docking|Material Handling|Forklift Operation|Pallet Management
SAP MM|SAP SD|SAP PP|Warehouse Management Systems|Supply Chain Analytics

# 17 Office Administration and Computing
Computer Literacy|Computer Hardware|Computer Troubleshooting|Operating System Installation|Software Installation
Microsoft Office|Microsoft Word|Microsoft PowerPoint|Microsoft Outlook|Microsoft Access
Google Docs|Google Sheets|Google Slides|Google Forms|Google Drive
Data Entry|Data Processing|Data Verification|Document Management|Records Management
Email Management|Calendar Management|Appointment Scheduling|Administrative Support|Executive Assistance
Virtual Assistance|Office Coordination|Reception Management|Front Desk Operations|Visitor Management
Travel Management|Travel Booking|Invoice Processing|Purchase Requisition|Office Inventory
Typing|Touch Typing|File Management|PDF Editing|Scanning and Printing
Internet Research|Online Form Management|Spreadsheet Management|Dashboard Reporting|Meeting Minutes
Minutes of Meeting|Business Correspondence|Memo Writing|Telephone Etiquette|Office Equipment Maintenance
Help Desk Support|IT Support|Technical Support|Remote Desktop Support|Ticket Management

# 18 Communication and Professional Skills
Communication Skills|Verbal Communication|Written Communication|Active Listening|Interpersonal Skills
Public Speaking|Presentation Skills|Professional Networking|Relationship Building|Customer Communication
Business Communication|Cross-Cultural Communication|Teamwork|Collaboration|Emotional Intelligence
Empathy|Adaptability|Flexibility|Time Management|Stress Management
Self Management|Self Motivation|Critical Thinking|Analytical Thinking|Creative Thinking
Innovation|Strategic Thinking|Logical Thinking|Attention to Detail|Multitasking
Prioritization|Planning and Organization|Work Ethics|Professional Ethics|Integrity
Accountability|Responsibility|Reliability|Patience|Resilience
Crisis Management|Complaint Handling|Customer Support|Technical Communication|Persuasion
Facilitation|Coaching|Feedback Management|Delegation|Supervision
Remote Team Management|Remote Work|Personal Branding|Networking Strategy|Interview Skills

# 19 Languages and Translation
English Speaking|English Writing|English Reading|English Grammar|English Translation
Bangla Speaking|Bangla Writing|Bangla Typing|Bangla Translation|Arabic Speaking
Arabic Writing|Arabic Translation|Hindi Speaking|Hindi Writing|Hindi Translation
Urdu Speaking|Urdu Writing|Urdu Translation|Chinese Speaking|Mandarin Chinese
Chinese Writing|Chinese Translation|Japanese Speaking|Japanese Writing|Japanese Translation
Korean Speaking|Korean Writing|Korean Translation|French Speaking|French Writing
French Translation|German Speaking|German Writing|German Translation|Spanish Speaking
Spanish Writing|Spanish Translation|Portuguese Speaking|Portuguese Translation|Italian Speaking
Italian Translation|Russian Speaking|Russian Translation|Turkish Speaking|Turkish Translation
Malay Speaking|Malay Translation|Indonesian Speaking|Indonesian Translation|Thai Speaking
Thai Translation|Localization|Transcription|Subtitling|Proofreading

# 20 Technical Trades and Other Skills
Automotive Mechanics|Automotive Diagnostics|Diesel Engine Repair|Motorcycle Repair|Vehicle Maintenance
Electrician Skills|Industrial Electrical Maintenance|Electronics Repair|Mobile Phone Repair|Computer Repair
Refrigeration and Air Conditioning|AC Repair|Refrigerator Repair|Generator Maintenance|Solar Panel Installation
CNC Machining|CNC Programming|Lathe Operation|Milling Machine Operation|Grinding Machine Operation
Welding|Arc Welding|MIG Welding|TIG Welding|Gas Cutting
Sheet Metal Fabrication|Metal Cutting|Metal Polishing|Machine Operation|Injection Molding
Plastic Manufacturing|Printing Press Operation|Offset Printing|Flexographic Printing|Label Printing
Leather Processing|Leather Goods Manufacturing|Footwear Manufacturing|Shoe Pattern Making|Bag Manufacturing
Handicraft|Pottery|Jewelry Making|Food Processing|Baking
Cooking|Professional Chef Skills|Hotel Management|Housekeeping|Security Management
Retail Store Management|Supermarket Operations|Cashier Skills|Point of Sale Operations|Entrepreneurial Skills
"""


def normalize(value):
    return " ".join(value.split()).lower()


def build_names():
    groups = []
    current_group = None
    seen = set()

    protected = {
        "quality control",
        "video editing",
    }

    for line in SKILL_GROUPS.splitlines():
        line = line.strip()

        if not line:
            continue

        if line.startswith("#"):
            current_group = []
            groups.append(current_group)
            continue

        if current_group is None:
            raise ValueError("Skill category not found.")

        for item in line.split("|"):
            name = " ".join(item.split())
            key = normalize(name)

            if not name or key in seen:
                continue

            current_group.append(name)
            seen.add(key)

    while sum(len(group) for group in groups) > 1000:
        eligible = [
            index
            for index, group in enumerate(groups)
            if any(
                normalize(name) not in protected
                for name in group
            )
        ]

        if not eligible:
            raise ValueError("Unable to balance skill groups.")

        index = max(
            eligible,
            key=lambda i: len(groups[i])
        )

        group = groups[index]

        for position in range(len(group) - 1, -1, -1):
            if normalize(group[position]) not in protected:
                group.pop(position)
                break

    return [
        name
        for group in groups
        for name in group
    ]


class Command(BaseCommand):
    help = "Seed 1000 unique skills into the central Skill library."

    def handle(self, *args, **options):
        names = build_names()
        normalized_names = [normalize(name) for name in names]

        if len(names) != 1000:
            raise ValueError(
                f"Expected 1000 skills, found {len(names)}."
            )

        if len(set(normalized_names)) != 1000:
            raise ValueError("Duplicate skill found in seed data.")

        with transaction.atomic():
            existing_names = {
                normalize(name)
                for name in Skill.objects.values_list(
                    "name", flat=True
                )
            }

            existing_slugs = {
                slug.lower()
                for slug in Skill.objects.values_list(
                    "slug", flat=True
                )
            }

            new_skills = []

            for name in names:
                normalized = normalize(name)

                if normalized in existing_names:
                    continue

                base = slugify(name) or "skill"
                slug = base[:50]
                counter = 0

                while slug.lower() in existing_slugs:
                    counter += 1

                    suffix = hashlib.sha256(
                        f"{normalized}:{counter}".encode()
                    ).hexdigest()[:10]

                    slug = f"{base[:39]}-{suffix}"

                new_skills.append(
                    Skill(
                        name=name,
                        slug=slug,
                        is_active=True,
                    )
                )

                existing_names.add(normalized)
                existing_slugs.add(slug.lower())

            Skill.objects.bulk_create(
                new_skills,
                batch_size=200,
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed skills: {len(names)}"
            )
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"New skills added: {len(new_skills)}"
            )
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Already existing: {len(names) - len(new_skills)}"
            )
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Total library skills: {Skill.objects.count()}"
            )
        )
