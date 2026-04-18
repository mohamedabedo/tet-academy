// src/i18n/translations.js

const t = {
  ar: {
    // App
    appName: "TET Academy",
    appSubtitle: "نظام إدارة الأعمال",
    loading: "جاري التحميل...",
    changeRole: "⇠ تغيير الصلاحية",
    save: "حفظ",
    cancel: "إلغاء",
    delete: "حذف",
    search: "ابحث...",
    all: "الكل",
    noData: "لا يوجد بيانات",
    confirm: "تأكيد",
    optional: "اختياري",
    notes: "ملاحظات",
    date: "التاريخ",
    total: "الإجمالي",
    actions: "إجراءات",

    // Login
    chooseRole: "اختار صلاحيتك",
    enterPin: "أدخل PIN",
    pinWrong: "PIN غلط — حاول تاني",
    login: "دخول",
    back: "رجوع",
    pinFor: "PIN الخاص بـ",

    // Roles
    roleAdmin: "أدمن",
    roleTeleSales: "تيلي سيلز",
    roleFinance: "فايننس",

    // Tabs
    tabDashboard: "الداشبورد",
    tabLeads: "اللـيدز",
    tabFollowups: "المتابعات",
    tabBookings: "الحجوزات",
    tabExpenses: "المصاريف",
    tabReports: "التقارير",

    // Dashboard
    monthRevenue: "إيرادات الشهر",
    netProfit: "صافي الربح",
    monthLeads: "ليدز الشهر",
    enrolledStudents: "طلاب مسجلين",
    todayFollowups: "متابعات اليوم",
    overdueFollowups: "⚠ متابعات متأخرة",
    overdueSubtitle: "تحتاج اتصال فوري",
    revenueVsExpenses: "الإيرادات vs المصاريف (6 أشهر)",
    leadsByStage: "توزيع الليدز بالمرحلة",
    urgentFollowups: "⚠ متابعات متأخرة — تحتاج تواصل فوري",
    conversionRate: "معدل التحويل",
    revenueLabel: "إيرادات",
    expensesLabel: "مصاريف",

    // Leads
    newLead: "+ ليد جديد",
    allStages: "كل المراحل",
    fullName: "الاسم الكامل",
    phone: "التليفون",
    source: "المصدر",
    interestedCourse: "الكورس المهتم بيه",
    currentStage: "المرحلة الحالية",
    nextFollowupDate: "تاريخ المتابعة القادمة",
    responsible: "المسؤول عنه",
    saveLead: "حفظ الليد",
    noLeads: "لا يوجد ليدز",
    followupCount: "متابعة",
    addFollowup: "↻ متابعة",
    viewDetails: "عرض التفاصيل",
    confirmDeleteLead: "هتحذف الليد ده؟",
    leadFile: "ملف",
    followupHistory: "سجل المتابعات",
    noFollowupsYet: "لا يوجد متابعات بعد",

    // Lead Stages
    stageNew: "جديد",
    stageContacted: "تم التواصل",
    stageInterested: "مهتم",
    stageOffered: "عرض أُرسل",
    stageEnrolled: "مسجّل ✓",
    stageLost: "خسارة ✗",

    // Follow-ups
    followupFor: "متابعة",
    followupDate: "تاريخ المتابعة",
    contactChannel: "قناة التواصل",
    outcome: "النتيجة",
    callNotes: "ملاحظات المكالمة",
    callNotesPlaceholder: "إيه اللي اتكلمنا فيه؟ الاعتراضات؟ الاهتمام؟",
    nextFollowup: "موعد المتابعة القادمة",
    saveFollowup: "حفظ المتابعة",
    noFollowups: "لا يوجد متابعات",
    today: "اليوم",
    lastWeek: "آخر أسبوع",
    by: "بواسطة",

    // Outcomes
    outcomeInterested: "تم التواصل – مهتم",
    outcomeNotInterested: "تم التواصل – مش مهتم",
    outcomeNoAnswer: "مش رد",
    outcomeEnrolled: "تم التسجيل",
    outcomePostponed: "مؤجل",
    outcomeLost: "خسارة نهائية",

    // Channels
    channelWhatsApp: "واتساب",
    channelCall: "مكالمة",
    channelInstaDM: "DM إنستجرام",
    channelFbDM: "DM فيسبوك",
    channelTikTok: "تيك توك",
    channelOther: "أخرى",

    // Bookings
    newBooking: "+ حجز جديد",
    studentName: "اسم الطالب",
    course: "الكورس",
    amount: "المبلغ",
    paymentMethod: "طريقة الدفع",
    linkToLead: "ربط بليد",
    selectLead: "— اختر ليد —",
    confirmBooking: "تأكيد الحجز",
    noBookings: "لا يوجد حجوزات",
    confirmDeleteBooking: "هتحذف الحجز؟",

    // Payment Methods
    payVodafone: "فودافون كاش",
    payInstaPay: "إنستا باي",
    payBank: "تحويل بنكي",
    payCash: "كاش",
    payOnline: "Online",

    // Expenses
    newExpense: "+ مصروف جديد",
    totalExpenses: "إجمالي المصاريف",
    category: "الفئة",
    description: "الوصف",
    saveExpense: "حفظ المصروف",
    noExpenses: "لا يوجد مصاريف مسجلة",
    confirmDeleteExpense: "هتحذف المصروف؟",
    expensePlaceholder: "مثال: إعلانات فيسبوك أبريل",

    // Expense Categories
    catMarketing: "إعلانات وتسويق",
    catSalaries: "رواتب وأجور",
    catPlatforms: "منصات وأدوات",
    catContent: "إنتاج محتوى",
    catAdmin: "مصاريف إدارية",
    catOther: "أخرى",

    // Sources
    srcFacebook: "فيسبوك",
    srcInstagram: "إنستجرام",
    srcTikTok: "تيك توك",
    srcWhatsApp: "واتساب",
    srcReferral: "إحالة صاحب",
    srcYouTube: "يوتيوب",
    srcOther: "أخرى",

    // Reports
    yearlyReport: "تقرير سنوي",
    totalRevenue: "إجمالي الإيرادات",
    totalExpensesKPI: "إجمالي المصاريف",
    profitMargin: "هامش الربح",
    month: "الشهر",
    leads: "الليدز",
    enrolled: "التسجيل",
    conversion: "التحويل",
    revenue: "الإيرادات",
    expenses: "المصاريف",
    profit: "صافي الربح",
    margin: "الهامش",
    plReport: "P&L + معدل التحويل الشهري",
    grandTotal: "الإجمالي",

    // Months
    months: ["يناير","فبراير","مارس","أبريل","مايو","يونيو","يوليو","أغسطس","سبتمبر","أكتوبر","نوفمبر","ديسمبر"],

    // Sidebar footer
    studentsCount: "طالب",
    expensesCount: "مصروف",

    // Overdue badge
    since: "منذ",
    urgentCallNeeded: "تحتاج اتصال فوري",
  },

  en: {
    // App
    appName: "TET Academy",
    appSubtitle: "Business Operating System",
    loading: "Loading...",
    changeRole: "⇠ Switch Role",
    save: "Save",
    cancel: "Cancel",
    delete: "Delete",
    search: "Search...",
    all: "All",
    noData: "No data available",
    confirm: "Confirm",
    optional: "Optional",
    notes: "Notes",
    date: "Date",
    total: "Total",
    actions: "Actions",

    // Login
    chooseRole: "Select your role",
    enterPin: "Enter PIN",
    pinWrong: "Wrong PIN — try again",
    login: "Login",
    back: "Back",
    pinFor: "PIN for",

    // Roles
    roleAdmin: "Admin",
    roleTeleSales: "Tele-Sales",
    roleFinance: "Finance",

    // Tabs
    tabDashboard: "Dashboard",
    tabLeads: "Leads",
    tabFollowups: "Follow-ups",
    tabBookings: "Bookings",
    tabExpenses: "Expenses",
    tabReports: "Reports",

    // Dashboard
    monthRevenue: "Monthly Revenue",
    netProfit: "Net Profit",
    monthLeads: "Monthly Leads",
    enrolledStudents: "Enrolled Students",
    todayFollowups: "Today's Follow-ups",
    overdueFollowups: "⚠ Overdue Follow-ups",
    overdueSubtitle: "Needs immediate contact",
    revenueVsExpenses: "Revenue vs Expenses (6 months)",
    leadsByStage: "Leads by Stage",
    urgentFollowups: "⚠ Overdue Follow-ups — Immediate Action Required",
    conversionRate: "Conversion Rate",
    revenueLabel: "Revenue",
    expensesLabel: "Expenses",

    // Leads
    newLead: "+ New Lead",
    allStages: "All Stages",
    fullName: "Full Name",
    phone: "Phone",
    source: "Source",
    interestedCourse: "Interested Course",
    currentStage: "Current Stage",
    nextFollowupDate: "Next Follow-up Date",
    responsible: "Assigned To",
    saveLead: "Save Lead",
    noLeads: "No leads yet",
    followupCount: "follow-up(s)",
    addFollowup: "↻ Follow Up",
    viewDetails: "View Details",
    confirmDeleteLead: "Delete this lead?",
    leadFile: "Lead Profile",
    followupHistory: "Follow-up History",
    noFollowupsYet: "No follow-ups recorded yet",

    // Lead Stages
    stageNew: "New",
    stageContacted: "Contacted",
    stageInterested: "Interested",
    stageOffered: "Offer Sent",
    stageEnrolled: "Enrolled ✓",
    stageLost: "Lost ✗",

    // Follow-ups
    followupFor: "Follow-up —",
    followupDate: "Follow-up Date",
    contactChannel: "Contact Channel",
    outcome: "Outcome",
    callNotes: "Call Notes",
    callNotesPlaceholder: "What was discussed? Objections? Interest level?",
    nextFollowup: "Next Follow-up Date",
    saveFollowup: "Save Follow-up",
    noFollowups: "No follow-ups recorded",
    today: "Today",
    lastWeek: "Last Week",
    by: "By",

    // Outcomes
    outcomeInterested: "Contacted – Interested",
    outcomeNotInterested: "Contacted – Not Interested",
    outcomeNoAnswer: "No Answer",
    outcomeEnrolled: "Enrolled",
    outcomePostponed: "Postponed",
    outcomeLost: "Final Loss",

    // Channels
    channelWhatsApp: "WhatsApp",
    channelCall: "Phone Call",
    channelInstaDM: "Instagram DM",
    channelFbDM: "Facebook DM",
    channelTikTok: "TikTok",
    channelOther: "Other",

    // Bookings
    newBooking: "+ New Booking",
    studentName: "Student Name",
    course: "Course",
    amount: "Amount",
    paymentMethod: "Payment Method",
    linkToLead: "Link to Lead",
    selectLead: "— Select Lead —",
    confirmBooking: "Confirm Booking",
    noBookings: "No bookings yet",
    confirmDeleteBooking: "Delete this booking?",

    // Payment Methods
    payVodafone: "Vodafone Cash",
    payInstaPay: "InstaPay",
    payBank: "Bank Transfer",
    payCash: "Cash",
    payOnline: "Online",

    // Expenses
    newExpense: "+ New Expense",
    totalExpenses: "Total Expenses",
    category: "Category",
    description: "Description",
    saveExpense: "Save Expense",
    noExpenses: "No expenses recorded",
    confirmDeleteExpense: "Delete this expense?",
    expensePlaceholder: "e.g. Facebook Ads – April",

    // Expense Categories
    catMarketing: "Marketing & Ads",
    catSalaries: "Salaries & Wages",
    catPlatforms: "Platforms & Tools",
    catContent: "Content Production",
    catAdmin: "Administrative",
    catOther: "Other",

    // Sources
    srcFacebook: "Facebook",
    srcInstagram: "Instagram",
    srcTikTok: "TikTok",
    srcWhatsApp: "WhatsApp",
    srcReferral: "Referral",
    srcYouTube: "YouTube",
    srcOther: "Other",

    // Reports
    yearlyReport: "Yearly Report",
    totalRevenue: "Total Revenue",
    totalExpensesKPI: "Total Expenses",
    profitMargin: "Profit Margin",
    month: "Month",
    leads: "Leads",
    enrolled: "Enrolled",
    conversion: "Conversion",
    revenue: "Revenue",
    expenses: "Expenses",
    profit: "Net Profit",
    margin: "Margin",
    plReport: "Monthly P&L + Conversion Rate",
    grandTotal: "Total",

    // Months
    months: ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"],

    // Sidebar footer
    studentsCount: "students",
    expensesCount: "expenses",

    // Overdue badge
    since: "Since",
    urgentCallNeeded: "Needs immediate contact",
  },
}

export default t
