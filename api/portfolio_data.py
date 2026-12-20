"""Structured portfolio and resume data for Saurav Poddar."""

from __future__ import annotations

from typing import Any

PORTFOLIO_DATA: dict[str, Any] = {
    "profile": {
        "name": "Saurav Poddar",
        "initials": "SP",
        "chatbot_name": "Saurav AI",
        "headline": "AI/ML Engineer & Full Stack Developer",
        "tagline": "Building RAG-powered LLM apps, Computer Vision systems, and end-to-end web products.",
        "location": "Gurugram, Haryana, India",
        "phone": "+91-9693281811",
        "email": "sauravpoddarengg@gmail.com",
        "availability": "Open to AI/ML Engineer & Full Stack Developer roles",
        "summary": (
            "AI/ML Engineer and Full Stack Developer with hands-on experience in RAG-based LLM applications "
            "(LangChain, Ollama, vector databases), computer vision (YOLO, CNNs), and end-to-end web "
            "development (React, Node.js, Express, PHP, MongoDB, MySQL). Built an ERP chatbot, a YOLO-based "
            "defect-detection system (95% accuracy), a 4-class brain tumor CNN classifier (93.6% test accuracy) "
            "with a Streamlit demo, and shipped live full-stack portals including BEU Results Portal and an Online Examination Portal."
        ),
        "links": {
            "linkedin": "https://www.linkedin.com/in/saurav-poddar-ba4488343",
            "github": "https://github.com/sauravpoddar453",
            "leetcode": "https://leetcode.com/u/sauravpoddar453",
            "live_portal": "https://spcreative.in",
        },
    },
    "stats": [
        {
            "id": "yolo-accuracy",
            "label": "YOLO Defect Accuracy",
            "value": 95,
            "suffix": "%",
            "detail": "Computer vision defect detection",
        },
        {
            "id": "cnn-accuracy",
            "label": "Brain Tumor CNN Accuracy",
            "value": 93.6,
            "suffix": "%",
            "decimals": 1,
            "detail": "Tested on 1,311 held-out MRI scans",
        },
        {
            "id": "leetcode",
            "label": "LeetCode DSA Solved",
            "value": 200,
            "suffix": "+",
            "detail": "Algorithms & problem solving",
        },
        {
            "id": "projects",
            "label": "Featured Projects",
            "value": 5,
            "suffix": "+",
            "detail": "AI/ML, CV & live full-stack apps",
        },
    ],
    "skills": [
        {
            "category": "Generative AI",
            "accent": "rose",
            "items": ["LLMs", "Ollama", "RAG (Retrieval-Augmented Generation)", "LangChain", "Vector Databases"],
        },
        {
            "category": "ML / Deep Learning",
            "accent": "indigo",
            "items": [
                "TensorFlow / Keras",
                "PyTorch",
                "CNNs",
                "YOLO",
                "scikit-learn",
                "OpenCV",
                "Data Augmentation",
                "Model Evaluation (Precision, Recall, F1)",
            ],
        },
        {
            "category": "Languages",
            "accent": "blue",
            "items": ["Python", "JavaScript (ES6+)", "PHP", "SQL"],
        },
        {
            "category": "Frontend",
            "accent": "cyan",
            "items": ["React", "HTML5", "CSS3", "Responsive Design"],
        },
        {
            "category": "Backend & Databases",
            "accent": "emerald",
            "items": [
                "Node.js",
                "Express.js",
                "FastAPI",
                "REST APIs",
                "JWT Auth",
                "Async Request Handling",
                "MySQL",
                "MongoDB",
                "Schema Design",
            ],
        },
        {
            "category": "Data & Analysis",
            "accent": "violet",
            "items": ["NumPy", "Matplotlib", "Seaborn", "Google Colab"],
        },
        {
            "category": "Deployment & Tools",
            "accent": "amber",
            "items": ["Docker", "Git", "Linux (CLI)", "Streamlit", "Web Hosting", "SEO Optimisation"],
        },
        {
            "category": "Core CS",
            "accent": "slate",
            "items": ["DSA", "OOP", "DBMS", "Operating Systems"],
        },
    ],
    "experience": [
        {
            "role": "Student Coordinator",
            "organization": "Training & Placement Cell, Purnea College of Engineering",
            "period": "Jul 2025 – Jun 2026",
            "location": "Purnea, Bihar",
            "type": "Leadership",
            "highlights": [
                "Single point of contact between recruiters and departments for 5+ placement drives (200+ students).",
                "Managed scheduling and documentation, and raised career-workshop participation by 30%.",
            ],
        },
        {
            "role": "Full Stack Web Development Trainee",
            "organization": "NIELIT Patna",
            "period": "May – Jun 2025",
            "location": "Patna, Bihar",
            "type": "Training / Internship",
            "highlights": [
                "Built and deployed 2 full-stack projects using Node.js, REST APIs and MySQL, from schema design to production.",
                "Improved API response time by restructuring async backend request handling; applied OOP design patterns and Git throughout.",
            ],
        },
    ],
    "projects": [
        {
            "id": "erp-chatbot",
            "title": "ERP Chatbot using Local LLMs",
            "category": "Generative AI",
            "badge": "Local LLM + RAG",
            "stack": ["Ollama", "LangChain", "RAG", "Vector Database", "Python"],
            "metric": "Natural-language ERP querying",
            "role": "Developer",
            "summary": (
                "Built an ERP chatbot on locally hosted LLMs (Ollama) using RAG, LangChain and a vector database, "
                "enabling users to query ERP data in natural language."
            ),
            "highlights": [
                "Runs private, locally hosted LLM inference with Ollama.",
                "Uses LangChain + Vector Database retrieval for grounded natural-language ERP queries.",
            ],
            "github_url": "https://github.com/sauravpoddar453",
            "live_url": "",
        },
        {
            "id": "defect-detection",
            "title": "Defect Detection System",
            "category": "Computer Vision",
            "badge": "95% Accuracy",
            "stack": ["YOLO", "OpenCV", "Python"],
            "metric": "95% detection accuracy",
            "role": "Developer",
            "summary": (
                "Developed a YOLO-based defect detection system covering data preparation, model training and "
                "evaluation; achieved 95% accuracy."
            ),
            "highlights": [
                "End-to-end computer vision pipeline from dataset preparation and labeling to training & evaluation.",
                "Achieved 95% accuracy on defect detection tasks using YOLO and OpenCV.",
            ],
            "github_url": "https://github.com/sauravpoddar453",
            "live_url": "",
        },
        {
            "id": "brain-tumor-cnn",
            "title": "Brain Tumor 4-Class Classification Using CNN",
            "category": "Deep Learning",
            "badge": "93.6% Test Accuracy",
            "stack": ["TensorFlow/Keras", "OpenCV", "Streamlit", "Python"],
            "metric": "93.6% accuracy on 1,311 test MRI scans",
            "role": "Final-year, team of 3",
            "summary": (
                "Built and trained a 5-layer CNN (688K parameters) on 5,600+ Kaggle MRI scans to classify Glioma, "
                "Meningioma, Pituitary and No Tumor; deployed an interactive Streamlit demo."
            ),
            "highlights": [
                "5-layer CNN (688K parameters) trained for 35 epochs with Adam and categorical crossentropy on 5,600+ MRI scans.",
                "OpenCV preprocessing & augmentation (rotation, flips, zoom, shear, shifts) plus Dropout (0.5) to prevent overfitting.",
                "Achieved 93.6% test accuracy on 1,311 held-out images (macro precision 93.7%, recall 93.2%, F1 93.2%).",
                "Deployed a Streamlit app: upload an MRI to get predicted class with per-class confidence scores (educational use only).",
            ],
            "github_url": "https://github.com/sauravpoddar453/Brain-Tumer-Detection",
            "live_url": "",
        },
        {
            "id": "beu-results-portal",
            "title": "BEU Results Portal",
            "category": "Full Stack",
            "badge": "Live Production",
            "stack": ["React", "PHP", "MySQL", "SEO"],
            "metric": "Indexed organically within 2 weeks",
            "role": "Solo project",
            "summary": (
                "Designed, built and deployed a public student result portal end-to-end: schema design, frontend, "
                "backend and hosting."
            ),
            "highlights": [
                "Shipped solo end-to-end from MySQL schema design and PHP backend to React frontend and live hosting.",
                "Applied SEO optimisation, achieving organic search indexing within 2 weeks of launch.",
            ],
            "github_url": "https://github.com/sauravpoddar453",
            "live_url": "https://spcreative.in",
        },
        {
            "id": "exam-portal",
            "title": "Online Examination Portal",
            "category": "Full Stack",
            "badge": "Live Proctored App",
            "stack": ["React", "Node.js", "Express", "MongoDB", "JWT"],
            "metric": "Live on Vercel • Proctoring & Auto-Grading",
            "role": "Solo Full-Stack Project",
            "summary": (
                "Built and deployed an end-to-end online assessment platform featuring role-based Teacher, Student, "
                "and Admin portals, real-time tab-switch proctoring, instant MCQ auto-grading, and performance analytics."
            ),
            "highlights": [
                "Role-based access control (Admin, Teacher, Student) secured with JWT authentication and 6-digit email password reset.",
                "Automated proctoring with real-time focus tracking, tab-switch detection, and auto-submission when time expires.",
                "Flexible question bank supporting MCQs, short answers, and essays with difficulty tags and instant objective auto-grading.",
                "Granular analytics dashboard for pass rates and score distributions, built on React 18 + Vite, Express REST API, and MongoDB (Mongoose).",
            ],
            "github_url": "https://github.com/sauravpoddar453",
            "live_url": "https://exam-portal-hazel-sigma.vercel.app",
        },
    ],
    "education": [
        {
            "degree": "B.Tech, Computer Science & Engineering (AI)",
            "institution": "Purnea College of Engineering, Purnea",
            "period": "Nov 2022 – Jun 2026",
            "score": "CGPA: 7.43",
        },
        {
            "degree": "Intermediate (PCM)",
            "institution": "S.N.N.R Chamtha College, Begusarai",
            "period": "2020 – 2022",
            "score": "65.6%",
        },
        {
            "degree": "Matriculation",
            "institution": "Vikas Vidhyalaya Dumri, Begusarai",
            "period": "2020",
            "score": "60.6%",
        },
    ],
    "certifications": [
        {
            "title": "LeetCode: 200+ DSA Problems Solved",
            "issuer": "LeetCode",
            "detail": "Consistent problem-solving across data structures and algorithms.",
            "url": "https://leetcode.com/u/sauravpoddar453",
        },
        {
            "title": "Cisco CCNA: Introduction to Networks",
            "issuer": "Cisco Networking Academy",
            "detail": "Certified in networking fundamentals, IP addressing, and protocols.",
            "url": "",
        },
    ],
}
