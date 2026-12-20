/* MECH Pure Bilingual Engine (100% Pure English <-> 100% Pure Bengali, zero mixed text / zero Banglish) */
(function () {
  const STORAGE_KEY = "mech_lang";

  // Exact-match phrase dictionary: Pure English -> Pure Formal Bengali
  const EN_TO_BN = {
    // Brand & Top Bar
    "Independent Workshop Marketplace": "স্বাধীন ওয়ার্কশপ মার্কেটপ্লেস",
    "Managed Vehicle Repair": "সমন্বিত গাড়ি ও মোটরসাইকেল মেরামত সেবা",
    "Workshops": "ওয়ার্কশপসমূহ",
    "Find & choose trusted car & bike workshops": "ঢাকা জুড়ে বিশ্বস্ত গাড়ি ও বাইক ওয়ার্কশপ খুঁজুন ও বেছে নিন",
    "Compare independent verified workshops in Bashundhara R/A, 300 Feet, 100 Feet, and Dhanmondi by specialty, rating, and availability — book your chosen workshop in 3 taps with written quote consent and 4-digit OTP protection.": "বসুন্ধরা আ/এ, ৩০০ ফিট, ১০০ ফিট ও ধানমন্ডিতে যাচাইকৃত স্বাধীন ওয়ার্কশপগুলোর দক্ষতা, রেটিং ও সময় তুলনা করুন এবং মাত্র ৩ ক্লিকে আপনার পছন্দের ওয়ার্কশপ বুক করুন।",
    "Find a Workshop": "ওয়ার্কশপ খুঁজুন",
    "Quick Repair Wizard": "বিস্তারিত বুকিং",
    "WORKSHOP MARKETPLACE · 3-TAP BOOKING": "ওয়ার্কশপ মার্কেটপ্লেস · ৩ ক্লিকে বুকিং",
    "Choose an independent workshop in your area": "আপনার এলাকার স্বাধীন ওয়ার্কশপ বেছে নিন",
    "Search by problem (wiring, battery, AC, brakes, tire) and area. Compare ratings and specialties, then book your chosen workshop directly in 3 taps.": "সমস্যা (ওয়্যারিং, ব্যাটারি, এসি, ব্রেক, পাংচার) ও এলাকা দিয়ে খুঁজুন। রেটিং দেখে মাত্র ৩ ক্লিকে আপনার পছন্দের ওয়ার্কশপ বুক করুন।",
    "All Categories": "সকল ক্যাটাগরি",
    "Every registered workshop": "নিবন্ধিত সকল ওয়ার্কশপ",
    "In-Home Service": "ইন-হোম সার্ভিস",
    "Mechanic comes to your parking": "মেকানিক আপনার পার্কিংয়ে আসবেন",
    "SOS Roadside": "জরুরি এসওএস",
    "Emergency breakdown rescue": "রাস্তায় জরুরি সহায়তা",
    "Drop in at garage · ৳0 visit fee": "গ্যারেজে সরাসরি আসুন · ভিজিট ফি ০ টাকা",
    "Search problem (e.g. wiring) OR workshop name": "সমস্যা (যেমন: ওয়্যারিং) অথবা ওয়ার্কশপের নাম খুঁজুন",
    "Search problem (wiring, AC, battery) or workshop name...": "সমস্যা (ওয়্যারিং, এসি, ব্যাটারি) বা ওয়ার্কশপের নাম লিখুন...",
    "All Dhaka Areas": "ঢাকার সকল এলাকা",
    "Vehicle": "যানবাহন",
    "Car & Motorcycle": "গাড়ি ও মোটরসাইকেল",
    "Car Only": "শুধুমাত্র গাড়ি",
    "Motorcycle Only": "শুধুমাত্র মোটরসাইকেল",
    "Search problem or workshop": "সমস্যা বা ওয়ার্কশপ খুঁজুন",
    "e.g. wiring, battery, AC, brake, puncture...": "যেমন: ওয়্যারিং, ব্যাটারি, এসি, ব্রেক, পাংচার...",
    "All Specialties": "সকল দক্ষতা",
    "Electrical & Wiring": "ইলেকট্রিক্যাল ও ওয়্যারিং",
    "Tire & Puncture": "চাকা ও পাংচার",
    "Brakes & Clutch": "ব্রেক ও ক্লাচ",
    "AC & Cooling": "এসি ও কুলিং",
    "OBD & Inspection": "কম্পিউটার স্ক্যান ও পরীক্ষা",
    "Engine & Overheating": "ইঞ্জিন ও ওভারহিটিং",
    "General Tune-Up": "সাধারণ সার্ভিসিং",
    "Independent Marketplace Notice:": "স্বাধীন মার্কেটপ্লেস বিজ্ঞপ্তি:",
    "MECH connects vehicle owners with independent registered workshops. You choose your preferred workshop directly; repair workmanship, spare parts, and on-site conduct are the sole responsibility of your chosen independent workshop.": "মেক গাড়ির মালিকদের নিবন্ধিত স্বাধীন ওয়ার্কশপের সাথে যুক্ত করে। আপনি নিজেই আপনার পছন্দের ওয়ার্কশপ নির্বাচন করেন; কাজের মান, যন্ত্রাংশ ও আচরণের সম্পূর্ণ দায়িত্ব আপনার নির্বাচিত স্বাধীন ওয়ার্কশপের।",
    "3-TAP QUICK BOOKING": "৩ ক্লিকে দ্রুত বুকিং",
    "Problem / Service Needed": "সমস্যা / প্রয়োজনীয় সেবা",
    "Exact Location / Address": "সঠিক ঠিকানা / অবস্থান",
    "Estimated Visit Fee (charged once):": "আনুমানিক ভিজিট ফি (একবারই প্রযোজ্য):",
    "I understand MECH is an independent workshop marketplace. I have chosen this workshop myself, and repair quality, spare parts, and mechanic conduct are the sole responsibility of my chosen workshop.": "আমি বুঝেছি যে মেক একটি স্বাধীন ওয়ার্কশপ মার্কেটপ্লেস। আমি নিজেই এই ওয়ার্কশপ নির্বাচন করেছি এবং কাজের মান, যন্ত্রাংশ ও মেকানিকের আচরণের সম্পূর্ণ দায়িত্ব আমার নির্বাচিত ওয়ার্কশপের।",
    "Confirm Booking Now": "এখনই বুকিং নিশ্চিত করুন",
    "WhatsApp Book": "হোয়াটসঅ্যাপ বুক",
    "Shop Open": "দোকান খোলা",
    "Shop Closed": "দোকান বন্ধ",
    "Full Details": "বিস্তারিত মোড",
    "Simple 3-Button Mode": "সহজ ৩-বাটন মোড",
    "New requests": "নতুন কাজ",
    "Active jobs": "চলমান কাজ",
    "Work history": "সম্পন্ন কাজ",
    "Earnings": "আয় ও হিসাব",
    "Operating daily 8:00 AM – 11:00 PM across Bashundhara R/A, 300ft, 100ft & Dhanmondi": "প্রতিদিন সকাল ৮:০০টা থেকে রাত ১১:০০টা পর্যন্ত বসুন্ধরা আ/এ, ৩০০ ফিট, ১০০ ফিট ও ধানমন্ডিতে চালু",
    "Verified partner workshops · Itemized quote consent · 4-digit OTP completion lock": "যাচাইকৃত পার্টনার ওয়ার্কশপ · লিখিত কোটেশন অনুমোদন · ৪ সংখ্যার ওটিপি নিরাপত্তা",
    "LIVE IN DHAKA · 8:00 AM – 11:00 PM DAILY": "ঢাকায় চালু · প্রতিদিন সকাল ৮:০০টা – রাত ১১:০০টা",

    // Navigation & Common Actions
    "Services": "সেবাসমূহ",
    "Diagnosis": "রোগ নির্ণয়",
    "How it works": "কাজের ধাপ",
    "Areas": "সেবা এলাকা",
    "Reviews": "রিভিউ",
    "Track booking": "বুকিং ট্র্যাক করুন",
    "Sign in": "সাইন ইন",
    "Sign out": "সাইন আউট",
    "Book a service": "সার্ভিস বুক করুন",
    "Book a Service": "সার্ভিস বুক করুন",
    "Book a Repair Service": "মেরামত সার্ভিস বুক করুন",
    "Book Inspection": "পরীক্ষা বুক করুন",
    "Book via WhatsApp": "হোয়াটসঅ্যাপে বুক করুন",
    "Book Now": "এখনই বুক করুন",
    "Refresh": "রিফ্রেশ করুন",
    "Download DB Backup": "ডেটাবেস ব্যাকআপ ডাউনলোড",
    "View public homepage": "হোমপেজ দেখুন",
    "Back to MECH homepage": "মেক হোমপেজে ফিরে যান",
    "Save": "সংরক্ষণ করুন",
    "Cancel": "বাতিল করুন",
    "Close": "বন্ধ করুন",
    "Continue": "পরবর্তী ধাপ",
    "Back": "পেছনে যান",
    "Submit": "জমা দিন",

    // Hero
    "Transparent car & motorcycle repair": "ঢাকা জুড়ে স্বচ্ছ গাড়ি ও মোটরসাইকেল মেরামত",
    "across Dhaka": "সেবা",
    "Connect directly with MECH-verified partner workshops in Bashundhara R/A, 300 Feet, 100 Feet, and Dhanmondi for SOS roadside, in-home, or workshop bay service. Select multiple issues or book a preliminary inspection before approving any repair cost.": "বসুন্ধরা আবাসিক এলাকা, ৩০০ ফিট, ১০০ ফিট এবং ধানমন্ডিতে মেক-যাচাইকৃত পার্টনার ওয়ার্কশপের সাথে সরাসরি যুক্ত হোন। রাস্তায় জরুরি সহায়তা, বাসার পার্কিংয়ে কিংবা ওয়ার্কশপে—যেকোনো মেরামতের আগে লিখিত কোটেশন অনুমোদন করুন।",
    "1 Visit Fee": "একটি মাত্র ভিজিট ফি",
    "Charged once even for multiple issues": "একাধিক সমস্যার জন্যও ভিজিট ফি একবারই",
    "Written Quotes": "লিখিত কোটেশন",
    "Approve parts & labour before work": "কাজ শুরুর আগে যন্ত্রাংশ ও মজুরি অনুমোদন",
    "4-Digit OTP": "৪ সংখ্যার ওটিপি",
    "Required with after-photo to close": "কাজ শেষ করতে ছবি ও ওটিপি বাধ্যতামূলক",
    "MECH OFFERS": "মেক অফারসমূহ",
    "DHAKA SERVICE AREAS": "ঢাকা সেবা এলাকাসমূহ",
    "DIAGNOSIS FIRST": "আগে পরীক্ষা করুন",
    "4 Zones": "৪টি এলাকা",
    "Dhaka Coverage": "ঢাকা কাভারেজ",
    "35–55m": "৩৫–৫৫ মিনিট",
    "Avg SOS Dispatch": "গড় জরুরি পৌঁছানো",
    "৳0 Hidden": "কোনো গোপন চার্জ নেই",
    "Quote Consent": "কোটেশন অনুমোদন",

    // Service Modes
    "DISPATCH CHANNELS": "সেবা গ্রহণের মাধ্যম",
    "Three ways to service your vehicle": "আপনার গাড়ি মেরামতের তিনটি সহজ মাধ্যম",
    "Every request is handled by an authorised MECH partner workshop within 25 km that matches your vehicle type and required repair capability.": "প্রতিটি অনুরোধ ২৫ কিলোমিটারের মধ্যে থাকা আপনার গাড়ির ধরন ও সমস্যার সাথে মানানসই অনুমোদিত মেক পার্টনার ওয়ার্কশপ দ্বারা পরিচালিত হয়।",
    "SOS / Roadside": "জরুরি রাস্তায় সহায়তা",
    "Roadside Breakdown Dispatch": "রাস্তায় জরুরি ব্রেকডাউন সহায়তা",
    "Stranded with a dead battery, flat tire, snapped clutch cable, or overheating engine? Nearest capable workshop dispatches immediately.": "ব্যাটারি ডাউন, চাকা পাংচার, ক্লাচ ক্যাবল ছিঁড়ে যাওয়া বা ইঞ্জিন অতিরিক্ত গরম হয়ে রাস্তায় আটকে গেছেন? নিকটতম ওয়ার্কশপ থেকে দ্রুত মেকানিক পাঠানো হবে।",
    "Book SOS Assistance": "জরুরি সহায়তা বুক করুন",
    "In-Home Parking": "বাসার পার্কিংয়ে সেবা",
    "At-Home Inspection & Repair": "বাসায় এসে পরীক্ষা ও মেরামত",
    "Scheduled inspection, oil service, brake pad replacement, electrical troubleshooting, and OBD scanning right in your residential garage.": "নির্ধারিত সময়ে পরীক্ষা, ইঞ্জিন অয়েল পরিবর্তন, ব্রেক প্যাড সার্ভিস, ইলেকট্রিক্যাল কাজ এবং কম্পিউটার স্ক্যানিং সরাসরি আপনার গ্যারেজে।",
    "Book Home Service": "হোম সার্ভিস বুক করুন",
    "In-Workshop Bay": "ওয়ার্কশপ সার্ভিস",
    "Priority Partner Workshop Bay": "অগ্রাধিকারভিত্তিক পার্টনার ওয়ার্কশপ সেবা",
    "Bring your car or motorcycle directly to a verified MECH partner bay for lift inspection, AC work, suspension, or master tune-up with zero visit fee.": "কোনো ভিজিট ফি ছাড়াই লিফট পরীক্ষা, এসি মেরামত, সাসপেনশন বা মাস্টার টিউন-আপের জন্য সরাসরি মেক পার্টনার ওয়ার্কশপে গাড়ি নিয়ে আসুন।",
    "Reserve Workshop Bay": "ওয়ার্কশপ স্লট বুক করুন",
    "৳0 visit fee": "ভিজিট ফি ০ টাকা",

    // Diagnosis Banner
    "Preliminary Inspection & Fault Finding": "প্রাথমিক পরীক্ষা ও ত্রুটি নির্ণয়",
    "Not sure what's wrong with your vehicle? Book an inspection.": "গাড়ির সমস্যা বুঝতে পারছেন না? আগে প্রাথমিক পরীক্ষা বুক করুন।",
    "Select optional symptoms—or none at all. A partner workshop inspects your vehicle, submits a documented diagnosis report with findings and checks performed, and sends an itemized repair quotation. If you choose not to repair, you pay only the disclosed visit and preliminary inspection fee.": "আপনি চাইলে লক্ষণ নির্বাচন করতে পারেন অথবা না করেই বুক করতে পারেন। পার্টনার ওয়ার্কশপ আপনার গাড়ি পরীক্ষা করে লিখিত রিপোর্ট ও খরচের তালিকা দেবে। মেরামত না করাতে চাইলে শুধুমাত্র নির্ধারিত ভিজিট ও পরীক্ষা ফি পরিশোধ করবেন।",
    "Book vehicle inspection": "গাড়ি পরীক্ষা বুক করুন",

    // Service Catalogue & Search
    "Car & motorcycle repair catalogue": "গাড়ি ও মোটরসাইকেল মেরামত তালিকা",
    "Browse standard estimated labour rates. In our booking wizard you can combine multiple issues in one visit or describe an unlisted issue.": "আদর্শ আনুমানিক মজুরি দেখুন। বুকিং করার সময় এক ভিজিটেই একাধিক সমস্যা একসাথে যোগ করতে পারবেন।",
    "All vehicles": "সকল যানবাহন",
    "Car services": "গাড়ির সেবা",
    "Motorcycle services": "মোটরসাইকেল সেবা",
    "Car Service": "গাড়ির সেবা",
    "Motorcycle": "মোটরসাইকেল",
    "Search services...": "সার্ভিস খুঁজুন (যেমন: ব্যাটারি, ব্রেক, এসি)...",
    "No matching services found.": "কোনো মিল পাওয়া যায়নি।",

    // How It Works
    "How MECH protects every repair": "প্রতিটি মেরামতে মেক কীভাবে আপনার সুরক্ষা নিশ্চিত করে",
    "Accountable workflow from dispatch to warranty—no verbal price surprises and no premature completion.": "বুকিং থেকে ওয়ারেন্টি পর্যন্ত স্বচ্ছ ও জবাবদিহিমূলক প্রক্রিয়া—কোনো অপ্রত্যাশিত খরচ নেই।",
    "Multi-Issue or Diagnosis Booking": "একাধিক সমস্যা অথবা পরীক্ষা বুকিং",
    "Choose saved or manual vehicle details, pick one or more problems (visit fee charged once), or book a preliminary diagnosis.": "সংরক্ষিত বা নতুন গাড়ির তথ্য দিন, এক বা একাধিক সমস্যা বেছে নিন অথবা প্রাথমিক পরীক্ষা বুক করুন।",
    "Written Quotation Consent": "লিখিত কোটেশন অনুমোদন",
    "After inspection, any parts, labour, or second-visit cost is itemized in a versioned quote. No extra repair starts without your approval.": "পরীক্ষার পর যন্ত্রাংশ ও মজুরির বিস্তারিত তালিকা দেওয়া হবে। আপনার অনুমতি ছাড়া কোনো বাড়তি কাজ শুরু হবে না।",
    "Fair Second-Visit Rules": "ন্যায্য দ্বিতীয় ভিজিট নীতিমালা",
    "Never charged a duplicate diagnosis fee. If a second trip happens due to workshop oversight, additional transport is strictly ৳0.": "দ্বিতীয়বার কখনোই ডায়াগনোসিস ফি নেওয়া হয় না। ওয়ার্কশপের ত্রুটির কারণে দ্বিতীয় ভিজিট হলে যাতায়াত খরচ সম্পূর্ণ ০ টাকা।",
    "OTP Lock & Workmanship Warranty": "ওটিপি নিরাপত্তা ও কাজের ওয়ারেন্টি",
    "Workshop uploads after-service photos and verifies your 4-digit OTP to mark repair completed, unlocking payment and written warranty.": "কাজ শেষে ছবি আপলোড ও আপনার ৪ সংখ্যার ওটিপি যাচাইয়ের পর কাজ সম্পন্ন হবে এবং ওয়ারেন্টি চালু হবে।",

    // Operating Areas
    "Dhaka operating areas & verified workshops": "ঢাকার সেবা এলাকাসমূহ ও যাচাইকৃত ওয়ার্কশপ",
    "Active daily from 8:00 AM to 11:00 PM across four connected Dhaka zones.": "ঢাকার চারটি প্রধান এলাকায় প্রতিদিন সকাল ৮:০০টা থেকে রাত ১১:০০টা পর্যন্ত চালু।",
    "Active Zone": "চালু এলাকা",
    "Bashundhara R/A": "বসুন্ধরা আবাসিক এলাকা",
    "All residential blocks (A–N), Evercare gate corridor, and apartment basement parking service.": "সকল আবাসিক ব্লক (এ–এন), এভারকেয়ার গেট সংলগ্ন এলাকা এবং অ্যাপার্টমেন্ট বেসমেন্ট পার্কিং সেবা।",
    "300 Feet Corridor": "৩০০ ফিট করিডোর",
    "Purbachal Express Highway roadside rescue, Kuril flyover approach, and surrounding sectors.": "পূর্বাচল এক্সপ্রেস হাইওয়ে জরুরি রাস্তায় সহায়তা, কুড়িল ফ্লাইওভার সংযোগ ও আশপাশের সেক্টর।",
    "100 Feet Corridor": "১০০ ফিট করিডোর",
    "Madani Avenue, Vatara, Notun Bazar, and adjacent residential & commuter routes.": "মাদানী এভিনিউ, ভাটারা, নতুন বাজার এবং সংলগ্ন আবাসিক ও প্রধান সড়কসমূহ।",
    "Dhanmondi": "ধানমন্ডি",
    "Roads 1–32, Satmasjid Road, Jigatola, Kalabagan, and residential garage dispatch.": "সড়ক ১–৩২, সাতমসজিদ রোড, জিগাতলা, কলাবাগান এবং আবাসিক গ্যারেজ সেবা।",
    "Book in Bashundhara": "বসুন্ধরায় বুক করুন",
    "Book on 300 Feet": "৩০০ ফিটে বুক করুন",
    "Book on 100 Feet": "১০০ ফিটে বুক করুন",
    "Book in Dhanmondi": "ধানমন্ডিতে বুক করুন",

    // Reviews, Track & FAQ
    "Verified customer reviews": "যাচাইকৃত গ্রাহক মতামত",
    "Submitted only by customers after OTP-verified service completion and payment confirmation.": "শুধুমাত্র ওটিপি-যাচাইকৃত কাজ ও পেমেন্ট সম্পন্ন হওয়ার পর গ্রাহকরা রিভিউ দিতে পারেন।",
    "No public customer reviews submitted yet": "এখনও কোনো গ্রাহক রিভিউ জমা হয়নি",
    "Reviews are unlocked strictly after OTP-verified repair completion and verified payment so every review is genuine.": "প্রতিটি রিভিউ যেন শতভাগ সত্য হয়, সেজন্য কাজ ও পেমেন্ট সম্পন্ন হওয়ার পরই রিভিউ দেওয়ার সুযোগ চালু হয়।",
    "Track a booking": "বুকিং ট্র্যাক করুন",
    "Track status": "অবস্থা দেখুন",
    "Frequently asked questions": "সচরাচর জিজ্ঞাসিত প্রশ্ন",
    "If I select 3 problems on my vehicle, do I pay 3 visit fees?": "আমি যদি গাড়ির ৩টি সমস্যা নির্বাচন করি, তবে কি ৩ বার ভিজিট ফি দিতে হবে?",
    "No. The initial visit fee is charged once per booking regardless of how many issues you select.": "না। আপনি যতগুলো সমস্যাই নির্বাচন করুন না কেন, প্রতি বুকিংয়ে প্রাথমিক ভিজিট ফি একবারই নেওয়া হয়।",
    "What if I decline repair after preliminary inspection?": "প্রাথমিক পরীক্ষার পর আমি যদি মেরামত না করাতে চাই?",
    "Your booking closes cleanly as Closed Without Repair and you pay only the upfront disclosed visit and inspection fee.": "আপনার বুকিং বাতিল হিসেবে বন্ধ হবে এবং আপনি শুধুমাত্র পূর্বে জানানো ভিজিট ও প্রাথমিক পরীক্ষা ফি পরিশোধ করবেন।",
    "Can a workshop update my bill without asking me?": "ওয়ার্কশপ কি আমার অনুমতি ছাড়া বিল বাড়াতে পারবে?",
    "Never. Workshop quotations remain pending until you explicitly review the itemized parts & labour breakdown and approve.": "কখনই না। যন্ত্রাংশ ও মজুরির বিস্তারিত তালিকা দেখে আপনি অনুমোদন না দেওয়া পর্যন্ত কোনো বিল কার্যকর হয় না।",

    // Footer
    "Service Modes": "সেবার ধরন",
    "SOS Roadside Assistance": "জরুরি রাস্তায় সহায়তা",
    "In-Home Parking Repair": "বাসার পার্কিংয়ে মেরামত",
    "In-Workshop Bay Service": "ওয়ার্কশপ বে সার্ভিস",
    "Preliminary Vehicle Diagnosis": "প্রাথমিক গাড়ি পরীক্ষা",
    "Operating Areas": "সেবা এলাকাসমূহ",
    "Account": "অ্যাকাউন্ট",
    "Customer Sign In / Register": "গ্রাহক সাইন ইন / নিবন্ধন",
    "Partner Workshop Portal": "পার্টনার ওয়ার্কশপ পোর্টাল",
    "© 2026 MECH Bangladesh. All rights reserved.": "© ২০২৬ মেক বাংলাদেশ। সর্বস্বত্ব সংরক্ষিত।",
    "Transparent vehicle care · Zero hidden charges": "স্বচ্ছ যানবাহন সেবা · কোনো গোপন চার্জ নেই",

    // WhatsApp Modal
    "WHATSAPP + WEBSITE SYNCED": "হোয়াটসঅ্যাপ ও ওয়েবসাইট সংযুক্ত",
    "Book a Mechanic via WhatsApp": "হোয়াটসঅ্যাপে মেকানিক বুক করুন",
    "Your booking is saved to MECH first so your service history, quotation, and 4-digit OTP stay in your account — then WhatsApp opens ready to send.": "আপনার বুকিং প্রথমে মেক ডেটাবেসে সংরক্ষিত হবে যাতে সার্ভিস ইতিহাস, কোটেশন ও ৪ সংখ্যার ওটিপি আপনার অ্যাকাউন্টে থাকে—এরপর হোয়াটসঅ্যাপ চ্যাট চালু হবে।",
    "Your Name": "আপনার নাম",
    "Bangladesh Mobile (WhatsApp)": "বাংলাদেশি মোবাইল নম্বর (হোয়াটসঅ্যাপ)",
    "Vehicle Type": "যানবাহনের ধরন",
    "Vehicle Model (optional)": "গাড়ির মডেল (ঐচ্ছিক)",
    "Dhaka Area": "ঢাকার এলাকা",
    "Service Mode": "সেবার ধরন",
    "Location / Street Address": "ঠিকানা / অবস্থান",
    "What is the problem?": "সমস্যা কী?",
    "Extra Notes (optional)": "অতিরিক্ত তথ্য (ঐচ্ছিক)",
    "Save to MECH & Open WhatsApp": "মেক-এ সংরক্ষণ করে হোয়াটসঅ্যাপ খুলুন",

    // Login & Register Page
    "Account sign in": "অ্যাকাউন্ট সাইন ইন",
    "Continue with Gmail / Google": "জিমেইল / গুগল দিয়ে এগিয়ে যান",
    "or sign in with mobile, email, or username": "অথবা মোবাইল নম্বর, ইমেইল বা ইউজারনেম দিয়ে প্রবেশ করুন",
    "Create account": "নতুন অ্যাকাউন্ট",
    "Sign in to MECH": "মেক-এ সাইন ইন করুন",
    "Enter your Bangladesh mobile number, Gmail, or username. You will be routed to your account workspace automatically.": "আপনার বাংলাদেশি মোবাইল নম্বর, জিমেইল বা ইউজারনেম লিখুন। আপনাকে স্বয়ংক্রিয়ভাবে আপনার পোর্টালে নিয়ে যাওয়া হবে।",
    "Mobile, Gmail, or username": "মোবাইল নম্বর, জিমেইল বা ইউজারনেম",
    "Password": "পাসওয়ার্ড",
    "Forgot password? Reset with 6-digit code": "পাসওয়ার্ড ভুলে গেছেন? ৬ সংখ্যার কোড দিয়ে রিসেট করুন",
    "Reset Password (1-Time Code)": "পাসওয়ার্ড রিসেট (একবার ব্যবহারযোগ্য কোড)",
    "Message MECH support on WhatsApp for a free 6-digit 15-minute reset code, then enter it below.": "বিনামূল্যে ১৫ মিনিটের জন্য কার্যকর ৬ সংখ্যার রিসেট কোড পেতে মেক সাপোর্টে হোয়াটসঅ্যাপ করুন এবং নিচে লিখুন।",
    "Registered Bangladesh mobile": "নিবন্ধিত বাংলাদেশি মোবাইল নম্বর",
    "6-Digit Reset Code": "৬ সংখ্যার রিসেট কোড",
    "New Password": "নতুন পাসওয়ার্ড",
    "Update Password": "পাসওয়ার্ড হালনাগাদ করুন",
    "Request Code on WhatsApp": "হোয়াটসঅ্যাপে কোড চান",
    "Create customer account": "গ্রাহক অ্যাকাউন্ট তৈরি করুন",
    "Full name": "পূর্ণ নাম",
    "Bangladesh mobile": "বাংলাদেশি মোবাইল নম্বর",
    "Default Dhaka area": "প্রধান ঢাকা এলাকা",
    "Email / Gmail (optional)": "ইমেইল / জিমেইল (ঐচ্ছিক)",
    "Username (optional)": "ইউজারনেম (ঐচ্ছিক)",
    "Password (minimum 8 characters)": "পাসওয়ার্ড (কমপক্ষে ৮ অক্ষর)",

    // Customer Portal & Booking Wizard Sidebar + Sections
    "Customer portal": "গ্রাহক পোর্টাল",
    "Dashboard": "ড্যাশবোর্ড",
    "Book a Service": "সার্ভিস বুক করুন",
    "Active Booking": "চলমান বুকিং",
    "Quotations & Approvals": "কোটেশন ও অনুমোদন",
    "My Vehicles": "আমার যানবাহন",
    "Booking History": "বুকিং ইতিহাস",
    "Invoices & Payments": "ইনভয়েস ও পেমেন্ট",
    "Membership": "সদস্যপদ",
    "Warranty Claims": "ওয়ারেন্টি দাবি",
    "Complaints & Support": "অভিযোগ ও সহায়তা",
    "Profile & Settings": "প্রোফাইল ও সেটিংস",
    "DHAKA SERVICE AREAS: Bashundhara R/A, 300ft, 100ft & Dhanmondi — 8:00 AM to 11:00 PM": "ঢাকা সেবা এলাকা: বসুন্ধরা আ/এ, ৩০০ ফিট, ১০০ ফিট ও ধানমন্ডি — সকাল ৮:০০টা থেকে রাত ১১:০০টা",
    "Customer dashboard": "গ্রাহক ড্যাশবোর্ড",
    "Book a repair": "মেরামত বুক করুন",
    "Book inspection": "পরীক্ষা বুক করুন",
    "Add phone in Settings": "সেটিংসে মোবাইল নম্বর যোগ করুন",
    "Your Google account is connected! Add your Bangladesh mobile number and default Dhaka address to complete your profile for faster booking.": "আপনার গুগল অ্যাকাউন্ট সংযুক্ত হয়েছে। দ্রুত বুকিংয়ের জন্য আপনার বাংলাদেশি মোবাইল নম্বর ও ঢাকার ঠিকানা যোগ করে প্রোফাইল সম্পূর্ণ করুন।",
    "Complete profile": "প্রোফাইল সম্পূর্ণ করুন",
    "Saved vehicles": "সংরক্ষিত যানবাহন",
    "Cars & motorcycles in garage": "গ্যারেজে সংরক্ষিত গাড়ি ও মোটরসাইকেল",
    "Total bookings": "মোট বুকিং",
    "Membership plan": "সদস্যপদ প্ল্যান",
    "Basic (Free)": "বেসিক (বিনামূল্যে)",
    "Active job status": "চলমান কাজের অবস্থা",
    "None open": "কোনো চলমান কাজ নেই",
    "Ready to dispatch": "বুকিংয়ের জন্য প্রস্তুত",
    "Current open booking": "বর্তমান চলমান বুকিং",
    "Manage booking": "বুকিং পরিচালনা করুন",
    "Rate your completed service": "সম্পন্ন সেবার মান মূল্যায়ন করুন",
    "Leave review": "রিভিউ দিন",
    "My garage": "আমার গ্যারেজ",
    "Manage vehicles": "যানবাহন পরিচালনা",
    "No saved vehicles yet. Add your car or motorcycle once for 1-click booking.": "এখনও কোনো যানবাহন সংরক্ষিত নেই। এক ক্লিকে বুকিংয়ের জন্য আপনার গাড়ি বা মোটরসাইকেল যোগ করুন।",
    "Not sure what is wrong?": "গাড়ির সমস্যা বুঝতে পারছেন না?",
    "Book a preliminary inspection first. Receive a structured diagnosis report and itemized quote before deciding on any repair.": "প্রথমে প্রাথমিক পরীক্ষা বুক করুন। যেকোনো মেরামতের সিদ্ধান্তের আগেই বিস্তারিত পরীক্ষা রিপোর্ট ও খরচের তালিকা পান।",
    "Book preliminary diagnosis": "প্রাথমিক পরীক্ষা বুক করুন",
    "Book": "বুক করুন",
    "My portal": "আমার পোর্টাল",
    "Step 1 · Vehicle": "ধাপ ১ · যানবাহন",
    "Step 2 · Problems": "ধাপ ২ · সমস্যা",
    "Step 3 · Location": "ধাপ ৩ · অবস্থান",
    "Step 4 · Review": "ধাপ ৪ · যাচাই",
    "Step 5 · Confirm": "ধাপ ৫ · নিশ্চিতকরণ",
    "Book a vehicle service": "যানবাহন সার্ভিস বুক করুন",
    "Multi-problem repair or preliminary inspection across Dhaka.": "ঢাকা জুড়ে একাধিক সমস্যা মেরামত অথবা প্রাথমিক পরীক্ষা বুক করুন।",
    "Choose vehicle": "যানবাহন নির্বাচন",
    "Problems or diagnosis": "সমস্যা বা পরীক্ষা",
    "Service mode": "সেবার ধরন",
    "Location & contact": "অবস্থান ও যোগাযোগ",
    "Estimate & confirm": "হিসাব ও নিশ্চিতকরণ",
    "Step 1 — Select vehicle type & details": "ধাপ ১ — যানবাহনের ধরন ও তথ্য নির্বাচন করুন",
    "Switching between Car and Motorcycle automatically clears problem selections so incompatible services are never mixed.": "গাড়ি এবং মোটরসাইকেলের মধ্যে পরিবর্তন করলে আগের নির্বাচিত সমস্যাগুলো স্বয়ংক্রিয়ভাবে পরিষ্কার হয়ে যায়।",
    "Car / SUV / Microbus": "গাড়ি / এসইউভি / মাইক্রোবাস",
    "Sedan, hatchback, hybrid, SUV & MPV": "সেডান, হ্যাচব্যাক, হাইব্রিড, এসইউভি ও এমপিভি",
    "Motorcycle / Scooter": "মোটরসাইকেল / স্কুটার",
    "Commuter, sports bike & scooter": "কমিউটার, স্পোর্টস বাইক ও স্কুটার",
    "Brand & model": "ব্র্যান্ড ও মডেল",
    "Registration number (optional)": "রেজিস্ট্রেশন নম্বর (ঐচ্ছিক)",
    "Odometer km (optional)": "অডোমিটার কিমি (ঐচ্ছিক)",
    "Continue to problem selection": "সমস্যা নির্বাচনে এগিয়ে যান",
    "My vehicles": "আমার যানবাহন",
    "Active bookings": "চলমান বুকিং",
    "Service history": "সার্ভিস ইতিহাস",
    "Invoices": "ইনভয়েস",
    "Warranty": "ওয়ারেন্টি",
    "Vouchers": "ভাউচার",
    "Complaints": "অভিযোগ",
    "Settings": "সেটিংস",
    "Notifications": "নোটিফিকেশন",
    "Sort By": "সাজান",
    "Recommended": "প্রস্তাবিত",
    "Nearest (Approx.)": "নিকটতম (আনুমানিক)",
    "Highest Rated": "সর্বোচ্চ রেটিং",
    "Most Reviewed": "সর্বাধিক রিভিউ",
    "Lowest Est. Price": "সর্বনিম্ন আনুমানিক মূল্য",
    "Available Now": "এখন চালু আছে",
    "New workshop": "নতুন ওয়ার্কশপ",
    "No reviews yet": "এখনো কোনো রিভিউ নেই",
    "Profile & Reviews": "প্রোফাইল ও রিভিউ",
    "Workshop profile": "ওয়ার্কশপ প্রোফাইল",
    "Reviews": "রিভিউসমূহ",
    "Mark all read": "সব পঠিত চিহ্নিত করুন",
    "No notifications yet.": "এখনো কোনো নোটিফিকেশন নেই।",
    "Accept Proposed Time": "প্রস্তাবিত সময় গ্রহণ করুন",
    "Acknowledge Vehicle Handover Condition": "গাড়ি হস্তান্তরের অবস্থা নিশ্চিত করুন",
    "Bashundhara R/A, 300ft, 100ft & Dhanmondi — 8:00 AM to 11:00 PM": "বসুন্ধরা আ/এ, ৩০০ ফিট, ১০০ ফিট ও ধানমন্ডি — সকাল ৮:০০টা থেকে রাত ১১:০০টা",
    "Verified partner workshops, upfront diagnosis & multi-problem estimates, and 4-digit OTP completion verification.": "যাচাইকৃত পার্টনার ওয়ার্কশপ, অগ্রিম পরীক্ষা ও একাধিক সমস্যার আনুমানিক হিসাব এবং ৪ সংখ্যার ওটিপি নিশ্চিতকরণ।",
    "Not sure what is wrong with your vehicle? Book a preliminary inspection": "গাড়িতে কী সমস্যা বুঝতে পারছেন না? প্রাথমিক পরীক্ষা বুক করুন",
    "Transparent visit and inspection charge with documented findings before you commit to any repair.": "যেকোনো মেরামতের সিদ্ধান্তের আগেই স্বচ্ছ ভিজিট ও পরীক্ষা ফি এবং লিখিত রিপোর্ট।",
    "Book Diagnosis": "পরীক্ষা বুক করুন",

    // Workshop & Admin Portals
    "MECH Workshop": "মেক ওয়ার্কশপ",
    "Partner Workshop Portal": "পার্টনার ওয়ার্কশপ পোর্টাল",
    "Workshop operations": "ওয়ার্কশপ কার্যক্রম",
    "MECH Admin": "মেক অ্যাডমিন",
    "Operations, Pricing & Dispatch Control": "কার্যক্রম, মূল্য ও ডিসপ্যাচ নিয়ন্ত্রণ",
    "MECH administration": "মেক প্রশাসন",
    "Overview": "সারসংক্ষেপ",
    "Live Dispatch": "সরাসরি ডিসপ্যাচ",
    "All Bookings": "সকল বুকিং",
    "Partner Workshops": "পার্টনার ওয়ার্কশপ",
    "Customers & Users": "গ্রাহক ও ব্যবহারকারী",
    "Service Catalogue": "সার্ভিস তালিকা",
    "Diagnosis Pricing": "পরীক্ষার মূল্য",
    "Quotations": "কোটেশনসমূহ",
    "Payments & Refunds": "পেমেন্ট ও রিফান্ড",
    "Settlements": "কমিশন ও নিষ্পত্তি",
    "Complaints & Warranty": "অভিযোগ ও ওয়ারেন্টি",
    "Memberships": "সদস্যপদ",
    "Vouchers": "ভাউচারসমূহ",
    "Homepage Ads": "হোমপেজ বিজ্ঞাপন",
    "Reports": "প্রতিবেদন",
    "Settings": "সেটিংস",
    "Notifications": "নোটিফিকেশন",
    "Sort By": "সাজান",
    "Recommended": "প্রস্তাবিত",
    "Nearest (Approx.)": "নিকটতম (আনুমানিক)",
    "Highest Rated": "সর্বোচ্চ রেটিং",
    "Most Reviewed": "সর্বাধিক রিভিউ",
    "Lowest Est. Price": "সর্বনিম্ন আনুমানিক মূল্য",
    "Available Now": "এখন চালু আছে",
    "New workshop": "নতুন ওয়ার্কশপ",
    "No reviews yet": "এখনো কোনো রিভিউ নেই",
    "Profile & Reviews": "প্রোফাইল ও রিভিউ",
    "Workshop profile": "ওয়ার্কশপ প্রোফাইল",
    "Reviews": "রিভিউসমূহ",
    "Mark all read": "সব পঠিত চিহ্নিত করুন",
    "No notifications yet.": "এখনো কোনো নোটিফিকেশন নেই।",
    "Accept Proposed Time": "প্রস্তাবিত সময় গ্রহণ করুন",
    "Acknowledge Vehicle Handover Condition": "গাড়ি হস্তান্তরের অবস্থা নিশ্চিত করুন",

    // MECH v3 Parallel Portal Phrases
    "Workshop Marketplace": "ওয়ার্কশপ মার্কেটপ্লেস",
    "Home & Book": "হোম ও বুকিং",
    "Track / Ongoing": "ট্র্যাক / চলমান",
    "My Vehicles": "আমার যানবাহন",
    "Work History": "সার্ভিসের ইতিহাস",
    "Memberships": "মেম্বারশিপ প্ল্যান",
    "Classic View": "ক্লাসিক ভিউ",
    "Sign in / Gmail": "সাইন ইন / জিমেইল",
    "Workshop Login": "ওয়ার্কশপ লগইন",
    "Apply as Partner Workshop": "পার্টনার ওয়ার্কশপ হিসেবে যোগ দিন",
    "Choose Your Verified Dhaka Workshop Directly": "সরাসরি আপনার পছন্দের যাচাইকৃত ঢাকা ওয়ার্কশপ বেছে নিন",
    "Book a Trusted Garage in 4 Simple Steps": "সহজ ৪টি ধাপে বিশ্বস্ত গ্যারেজ বুক করুন",
    "SOS Emergency Rescue": "জরুরি এসওএস সহায়তা",
    "In-Home / Parking Service": "বাসা / পার্কিংয়ে সার্ভিস",
    "In-Workshop Bay Booking": "গ্যারেজে গিয়ে সার্ভিস বুকিং",
    "Get Immediate Help (8 AM–11 PM)": "তাৎক্ষণিক সহায়তা নিন (সকাল ৮টা–রাত ১১টা)",
    "Choose Home Workshop": "হোম সার্ভিস ওয়ার্কশপ বেছে নিন",
    "Reserve Workshop Bay": "ওয়ার্কশপ বে রিজার্ভ করুন",
    "Select from My Vehicles": "আমার সংরক্ষিত গাড়ি বেছে নিন",
    "+ Book for Another Vehicle": "+ অন্য গাড়ির জন্য বুক করুন",
    "I don't know what's wrong": "কী সমস্যা তা নিশ্চিত নই",
    "I already have my own spare parts (Labour-only work)": "আমার কাছে যন্ত্রাংশ আছে (শুধু মজুরি)",
    "Turn On GPS / Detect Location": "জিপিএস চালু করুন / অবস্থান খুঁজুন",
    "Book Mechanic Now": "এখনই মেকানিক বুক করুন",
    "Expand to All Dhaka Workshops": "সমগ্র ঢাকার ওয়ার্কশপ দেখুন",
    "Details & Reviews": "বিস্তারিত ও রিভিউ",
    "Choose Workshop": "ওয়ার্কশপ নির্বাচন করুন",
    "Paid & Disbursed": "পরিশোধিত ও নিষ্পত্তিকৃত",
    "Home": "হোম",
    "Book Service": "সার্ভিস বুক করুন",
    "Track Job": "কাজ ট্র্যাক করুন",
    "History": "ইতিহাস",
    "List Your Workshop": "আপনার ওয়ার্কশপ যুক্ত করুন",
    "Workshop Portal": "ওয়ার্কশপ পোর্টাল",
    "Workshop Marketplace BD": "ওয়ার্কশপ মার্কেটপ্লেস বাংলাদেশ",
    "Book via WhatsApp": "হোয়াটসঅ্যাপে বুক করুন",
    "How MECH Protects Customers": "মেক যেভাবে গ্রাহকদের সুরক্ষা দেয়",
    "Genuine Customer Reviews": "প্রকৃত গ্রাহকদের মতামত",
    "Featured Offers & Partner Promotions": "বিশেষ অফার ও পার্টনার প্রোমোশন",
    "Switch Workshop": "ওয়ার্কশপ পরিবর্তন করুন",
    "Cancel Booking": "বুকিং বাতিল করুন",
    "Approve Second Visit": "দ্বিতীয় ভিজিট অনুমোদন করুন",
    "Acknowledge Vehicle Condition": "গাড়ির অবস্থা নিশ্চিত করুন",
    "Report Issue / Billing Dispute": "অভিযোগ / বিল সংক্রান্ত আপত্তি জানান",
    "Submit Warranty Claim": "ওয়ারেন্টি দাবি জমা দিন",
    "Back to Marketplace": "মার্কেটপ্লেসে ফিরে যান",
    "Vehicles, workshops, and repairs in one marketplace": "গাড়ি, ওয়ার্কশপ ও মেরামত সেবা একই প্ল্যাটফর্মে",
    "Sign in to manage bookings, saved vehicles, workshop quotes, and verified repairs across Dhaka.": "ঢাকায় আপনার বুকিং, সংরক্ষিত গাড়ি, কোটেশন ও মেরামতের ইতিহাস পরিচালনা করতে সাইন ইন করুন।",
    "Choose your Dhaka workshop directly": "সরাসরি আপনার ঢাকার ওয়ার্কশপ বেছে নিন",
    "Dhaka · 8:00 AM – 11:00 PM · Verified garages": "ঢাকা · সকাল ৮:০০ – রাত ১১:০০ · যাচাইকৃত গ্যারেজ",
    "Book a workshop": "ওয়ার্কশপ বুক করুন",
    "SOS breakdown help": "জরুরি এসওএস সহায়তা",
    "Get roadside help": "রাস্তায় সহায়তা নিন",
    "Choose home workshop": "হোম ওয়ার্কশপ বেছে নিন",
    "Reserve workshop bay": "ওয়ার্কশপ বে রিজার্ভ করুন",
    "Doorstep visit": "ডোরস্টেপ ভিজিট",
    "Free bay visit (৳0)": "বিনা মূল্যে বে ভিজিট (৳০)",
    "Track live order": "লাইভ অর্ডার ট্র্যাক করুন",
    "4-digit OTP protected": "৪-সংখ্যার ওটিপি সুরক্ষিত",
    "Track": "ট্র্যাক করুন",
    "Own a Dhaka garage": "ঢাকায় আপনার গ্যারেজ আছে",
    "Zero listing fee": "লিস্টিং ফি নেই",
    "Apply as partner workshop": "পার্টনার ওয়ার্কশপ হিসেবে আবেদন করুন",
    "Featured offers & partner updates": "বিশেষ অফার ও পার্টনার আপডেট",
    "How MECH protects customers": "মেক যেভাবে গ্রাহক সুরক্ষা নিশ্চিত করে",
    "Approval-first billing": "অনুমোদন-ভিত্তিক বিলিং",
    "SOS rescue": "এসওএস সহায়তা",
    "In-home visit": "বাসায় ভিজিট",
    "Workshop bay": "ওয়ার্কশপ বে",
    "Quick workshop finder": "দ্রুত ওয়ার্কশপ খুঁজুন",
    "SOS": "এসওএস",
    "In-Home": "বাসায় সার্ভিস",
    "In-Workshop": "ওয়ার্কশপে গিয়ে",
    "Car": "গাড়ি",
    "Search issue (brake, wiring, AC)": "সমস্যা লিখুন (ব্রেক, ওয়্যারিং, এসি)",
    "Not sure what's wrong": "কী সমস্যা বুঝতে পারছি না",
    "No matching catalog issue — pick inspection or browse all": "তালিকায় মিল পাওয়া যায়নি — পরীক্ষা বেছে নিন বা সবগুলো দেখুন",
    "Selected option": "নির্বাচিত বিকল্প",
    "Selected issue": "নির্বাচিত সমস্যা",
    "Workshop inspection first": "প্রথমে ওয়ার্কশপ পরীক্ষা",
    "Dhaka 20 km search": "ঢাকা ২০ কিমি এলাকা",
    "Open 8 AM – 11 PM daily": "প্রতিদিন সকাল ৮টা – রাত ১১টা খোলা",
    "Find SOS garages": "এসওএস গ্যারেজ খুঁজুন",
    "Find workshops": "ওয়ার্কশপ খুঁজুন",
    "Browse garages": "গ্যারেজ দেখুন",
    "Service Street / House Address *": "সার্ভিসের রাস্তা ও বাসার ঠিকানা *",
    "House, Road, Block (Dhaka)": "বাসা, রোড, ব্লক (ঢাকা)",
    "Brake Pad & Disc Servicing": "ব্রেক প্যাড ও ডিস্ক সার্ভিসিং",
    "Brake Pad, Rotor & ABS Check": "ব্রেক প্যাড, রোটর ও এবিএস পরীক্ষা",
    "Car AC Cooling & Gas Refill": "গাড়ির এসি কুলিং ও গ্যাস রিফিল",
    "Car Dead Battery / Jumpstart": "গাড়ির ডেড ব্যাটারি ও জাম্পস্টার্ট",
    "Car Won't Start / OBD Scan": "গাড়ি স্টার্ট না হওয়া ও ওবিডি স্ক্যান",
    "Chain Sprocket Tune & Lube": "চেইন স্প্রকেট টিউন ও লুব্রিক্যান্ট",
    "Clutch Cable & Free-Play Fix": "ক্লাচ কেবল ও ফ্রি-প্লে ঠিক করা",
    "Clutch Cable / Free-Play & Jerking": "ক্লাচ কেবল, ফ্রি-প্লে ও ঝাঁকুনি",
    "Dead Battery / Self-Start Fix": "ডেড ব্যাটারি ও সেলফ-স্টার্ট সমাধান",
    "Engine Oil & Filter Change": "ইঞ্জিন অয়েল ও ফিল্টার পরিবর্তন",
    "Engine Overheating & Coolant Fix": "ইঞ্জিন অতিরিক্ত গরম ও কুল্যান্ট সমাধান",
    "Engine Won't Start / Spark Plug": "ইঞ্জিন স্টার্ট না হওয়া ও স্পার্ক প্লাগ",
    "Flat Tire / Puncture Repair": "পাংচার বা ফ্ল্যাট টায়ার মেরামত",
    "Flat Tire / Stepney Swap & Patch": "ফ্ল্যাট টায়ার ও স্টেপনি পরিবর্তন",
    "Full Bike Master Tune-Up": "মোটরসাইকেল সম্পূর্ণ মাস্টার টিউন-আপ",
    "Periodic Car Tune-Up & Oil Service": "নিয়মিত গাড়ি টিউন-আপ ও অয়েল সার্ভিস",
    "Steering & Suspension Noise Check": "স্টিয়ারিং ও সাসপেনশন শব্দ পরীক্ষা",
    "Services": "সেবাসমূহ",
    "Support": "সহায়তা",
    "Contact": "যোগাযোগ",
    "Payment options": "পেমেন্ট পদ্ধতি",
    "SOS Roadside Rescue": "জরুরি এসওএস সহায়তা",
    "In-Home Mechanic Visit": "বাসায় মেকানিক ভিজিট",
    "In-Workshop Bay Booking": "ওয়ার্কশপ বে বুকিং",
    "My Vehicles Garage": "আমার যানবাহন গ্যারেজ",
    "MECH Care Plans": "মেক কেয়ার প্ল্যান",
    "Track Live Order": "লাইভ অর্ডার ট্র্যাক করুন",
    "Work History & Invoices": "কাজের ইতিহাস ও ইনভয়েস",
    "Partner Workshop Portal": "পার্টনার ওয়ার্কশপ পোর্টাল",
    "Apply as Partner Garage": "পার্টনার গ্যারেজ হিসেবে যুক্ত হন",
    "Book / Chat on WhatsApp": "হোয়াটসঅ্যাপে বুক বা চ্যাট করুন",
    "Inspection & Billing Terms": "পরীক্ষা ও বিলিং নীতিমালা",
    "Warranty Policy": "ওয়ারেন্টি নীতিমালা",
    "No account needed for SOS rescue or quick booking. Compare verified car and motorcycle workshops within 20 km by rating, distance, and upfront price.": "এসওএস সহায়তা বা দ্রুত বুকিংয়ের জন্য অ্যাকাউন্টের প্রয়োজন নেই। ২০ কিমির মধ্যে যাচাইকৃত গাড়ি ও মোটরসাইকেল ওয়ার্কশপগুলোর রেটিং, দূরত্ব ও পূর্ব-নির্ধারিত মূল্য তুলনা করুন।",
    "Stranded on the road? Share GPS, select an open nearby workshop within 20 km, and request urgent dispatch": "রাস্তায় আটকা পড়েছেন? জিপিএস শেয়ার করে ২০ কিমির মধ্যে খোলা ওয়ার্কশপ বেছে নিন এবং জরুরি সহায়তার অনুরোধ পাঠান",
    "Mechanic visits your home, apartment basement, or office parking at your chosen Dhaka slot": "আপনার নির্ধারিত সময়ে ঢাকার বাসা, অ্যাপার্টমেন্ট পার্কিং বা অফিস পার্কিংয়ে মেকানিক পৌঁছে যাবেন",
    "Drive straight to your chosen Dhaka workshop bay with an itemized quote and reserved slot": "পূর্ব-নির্ধারিত মূল্যতালিকা ও রিজার্ভকৃত স্লটসহ সরাসরি আপনার পছন্দের ঢাকা ওয়ার্কশপে যান",
    "Book over WhatsApp with synced history": "হোয়াটসঅ্যাপে বুক করুন (ইতিহাস সংরক্ষিত থাকবে)",
    "Receive direct car and motorcycle service bookings across Bashundhara R/A, 300ft, 100ft, and Dhanmondi.": "বসুন্ধরা আবাসিক এলাকা, ৩০০ ফিট, ১০০ ফিট ও ধানমন্ডিতে সরাসরি গাড়ি ও মোটরসাইকেল সার্ভিসের বুকিং গ্রহণ করুন।",
    "Verified announcements": "যাচাইকৃত ঘোষণা",
    "1. Pick your workshop": "১. নিজেই ওয়ার্কশপ বেছে নিন",
    "Compare verified workshops inside 20 km instead of blind mechanic assignment.": "অজানা মেকানিক অ্যাসাইনমেন্টের বদলে ২০ কিমির মধ্যে যাচাইকৃত ওয়ার্কশপ তুলনা করুন।",
    "2. Zero surprise billing": "২. কোনো অপ্রত্যাশিত বিল নয়",
    "Every revised quote and second-visit request requires your explicit approval.": "সংশোধিত প্রতিটি কোটেশন ও দ্বিতীয় ভিজিটের জন্য আপনার স্পষ্ট সম্মতি বাধ্যতামূলক।",
    "3. Before & after evidence": "৩. কাজের আগে ও পরের প্রমাণ",
    "Handover checklist and before/after repair photos stay permanently in your work history.": "গাড়ি হস্তান্তরের চেকলিস্ট এবং কাজের আগে ও পরের ছবি স্থায়ীভাবে আপনার ইতিহাসে সংরক্ষিত থাকে।",
    "4. 4-digit OTP closure": "৪. ৪-সংখ্যার ওটিপিতে কাজ সমাপ্তি",
    "Workshop closes your job only after entering your secret 4-digit completion OTP.": "আপনার দেওয়া গোপন ৪-সংখ্যার ওটিপি যাচাই ছাড়া ওয়ার্কশপ কাজ সম্পন্ন করতে পারবে না।",
    "Verified customer reviews": "যাচাইকৃত গ্রাহকদের মতামত",
    "Dhaka Operating Hours: 8:00 AM – 11:00 PM · Bashundhara R/A, 300ft, 100ft & Dhanmondi": "ঢাকায় সেবার সময়: সকাল ৮:০০টা – রাত ১১:০০টা · বসুন্ধরা আ/এ, ৩০০ ফিট, ১০০ ফিট ও ধানমন্ডি",
    "Instant SOS": "তাৎক্ষণিক এসওএস",
    "MECH Bangladesh": "মেক বাংলাদেশ",
    "8:00 AM – 11:00 PM · Daily": "সকাল ৮:০০টা – রাত ১১:০০টা · প্রতিদিন",
    "Verified car & motorcycle workshops for SOS rescue, home visits, and bay service.": "এসওএস সহায়তা, বাসায় ভিজিট ও ওয়ার্কশপ সার্ভিসের জন্য যাচাইকৃত গাড়ি ও মোটরসাইকেল ওয়ার্কশপ।",
    "Quick access": "দ্রুত প্রবেশ",
    "Support & partners": "সহায়তা ও পার্টনার",
    "WhatsApp": "হোয়াটসঅ্যাপ",
    "Cash · bKash · Nagad": "নগদ · বিকাশ · নগদ",
    "Sign in required": "সাইন ইন প্রয়োজন",
    "Sign in first to access My Vehicles": "আমার যানবাহন দেখতে প্রথমে সাইন ইন করুন",
    "Please sign in or create your MECH account to save multiple cars and motorcycles with photos, auto-loaded specs, oil change alerts, and 1-tap booking.": "একাধিক গাড়ি ও মোটরসাইকেলের ছবি, স্বয়ংক্রিয় তথ্য, অয়েল রিমাইন্ডার এবং ১-ক্লিক বুকিং সংরক্ষণ করতে অনুগ্রহ করে সাইন ইন বা অ্যাকাউন্ট তৈরি করুন।",
    "Sign in first to view Work History & Invoices": "কাজের ইতিহাস ও ইনভয়েস দেখতে প্রথমে সাইন ইন করুন",
    "Sign in to access your completed repair records, approved quotation versions, before/after photos, and workmanship warranty certificates.": "আপনার সম্পন্ন মেরামতের রেকর্ড, অনুমোদিত কোটেশন, কাজের আগে ও পরের ছবি এবং ওয়ারেন্টি সনদ দেখতে সাইন ইন করুন।",
    "Sign in to your MECH Account": "আপনার মেক অ্যাকাউন্টে সাইন ইন করুন",
    "Sign in with Google (1-tap) or mobile/email credentials to manage saved vehicles, default addresses, memberships, and repair history.": "সংরক্ষিত যানবাহন, ঠিকানা, সদস্যপদ ও মেরামতের ইতিহাস পরিচালনা করতে গুগল বা মোবাইল/ইমেইল দিয়ে সাইন ইন করুন।",
    "Sign in / Continue with Google": "সাইন ইন / গুগল দিয়ে এগিয়ে যান",
    "Create free account": "বিনামূল্যে অ্যাকাউন্ট খুলুন",
    "Need urgent roadside or guest help right now?": "এখনই জরুরি রাস্তায় সহায়তা প্রয়োজন?",
    "Book SOS without login": "লগইন ছাড়াই এসওএস বুক করুন",
    "Have an account? Sign in to use saved vehicles & save history": "অ্যাকাউন্ট আছে? সংরক্ষিত গাড়ি ও ইতিহাস ব্যবহার করতে সাইন ইন করুন",
    "Or continue booking directly below — no account needed for SOS rescue or quick guest booking.": "অথবা নিচে সরাসরি বুকিং চালিয়ে যান — এসওএস বা দ্রুত গেস্ট বুকিংয়ের জন্য অ্যাকাউন্টের প্রয়োজন নেই।",
    "Find & Track Live Job": "লাইভ কাজ খুঁজুন ও ট্র্যাক করুন",
    "Sign in to load my bookings": "আমার বুকিং দেখতে সাইন ইন করুন",
    "Please sign in first to access My Vehicles.": "আমার যানবাহন দেখতে অনুগ্রহ করে প্রথমে সাইন ইন করুন।",
    "Please sign in first to view your Work History.": "কাজের ইতিহাস দেখতে অনুগ্রহ করে প্রথমে সাইন ইন করুন।",
    "Please sign in to access your MECH Account.": "আপনার মেক অ্যাকাউন্টে প্রবেশ করতে সাইন ইন করুন।",
    "Please sign in first to subscribe.": "সাবস্ক্রাইব করতে অনুগ্রহ করে প্রথমে সাইন ইন করুন।",
    "Verified Dhaka car & motorcycle workshops for SOS rescue, In-Home doorstep mechanics, and In-Workshop service.": "এসওএস সহায়তা, বাসায় মেকানিক ভিজিট এবং ওয়ার্কশপ সার্ভিসের জন্য ঢাকার যাচাইকৃত গাড়ি ও মোটরসাইকেল ওয়ার্কশপ।",
    "Cash on completion · bKash · Nagad · Bank transfer": "কাজ শেষে নগদ · বিকাশ · নগদ · ব্যাংক ট্রান্সফার",
    "Bashundhara R/A · 300ft · 100ft · Dhanmondi | 8:00 AM – 11:00 PM": "বসুন্ধরা আ/এ · ৩০০ ফিট · ১০০ ফিট · ধানমন্ডি | সকাল ৮:০০টা – রাত ১১:০০টা",
    "Book a Service": "সার্ভিস বুক করুন",
    "Explore Bike Services": "বাইক সার্ভিস দেখুন",
    "Explore Car Services": "গাড়ি সার্ভিস দেখুন",
    "Change Service Type": "সেবার ধরন পরিবর্তন করুন",
    "1. Vehicle & Issue": "১. যানবাহন ও সমস্যা",
    "2. GPS Location": "২. জিপিএস অবস্থান",
    "3. Open Workshops": "৩. খোলা ওয়ার্কশপ",
    "4. Confirm Order": "৪. অর্ডার নিশ্চিত করুন",
    "Vehicle Type (Filters Matching Workshops)": "যানবাহনের ধরন (উপযুক্ত ওয়ার্কশপ দেখাতে)",
    "Car / SUV": "গাড়ি / এসইউভি",
    "Vehicle Model (e.g. Tata Nexon XZ, Toyota Premio, FZ-S)": "যানবাহনের মডেল (যেমন: Tata Nexon XZ, Toyota Premio, FZ-S)",
    "Type brand/model to auto-load specs...": "তথ্য পেতে ব্র্যান্ড বা মডেল লিখুন...",
    "Select Problem(s) — Optional & Multi-Select (Zero Preselected)": "সমস্যা নির্বাচন করুন — ঐচ্ছিক ও একাধিক (পূর্ব-নির্বাচিত নয়)",
    "I don't know what's wrong": "কী সমস্যা বুঝতে পারছি না",
    "Selected: I don't know what's wrong": "নির্বাচিত: কী সমস্যা বুঝতে পারছি না",
    "Preliminary Diagnosis & Inspection": "প্রাথমিক রোগ নির্ণয় ও পরীক্ষা",
    "Mechanic will inspect your vehicle, report root cause & photos, and get your approval before repair billing starts.": "মেকানিক আপনার গাড়ি পরীক্ষা করে ছবিসহ সমস্যার কারণ জানাবেন এবং মেরামত বিল শুরুর আগে আপনার সম্মতি নেবেন।",
    "Search problems (e.g. wiring, brake, battery, AC, flat tyre)...": "সমস্যা খুঁজুন (যেমন: ওয়্যারিং, ব্রেক, ব্যাটারি, এসি, পাংচার)...",
    "I already have my own spare parts (Labour-only work)": "আমার কাছে নিজস্ব যন্ত্রাংশ আছে (শুধু শ্রম খরচ)",
    "Describe sound, leak, or symptom (optional)...": "শব্দ, লিক বা উপসর্গ লিখুন (ঐচ্ছিক)...",
    "Next: GPS & Location": "পরবর্তী: জিপিএস ও অবস্থান",
    "Back to Location": "অবস্থানে ফিরে যান",
    "Open Workshops Within 20 km": "২০ কিমির মধ্যে খোলা ওয়ার্কশপ",
    "All Open Dhaka Workshops": "ঢাকার সকল খোলা ওয়ার্কশপ",
    "Expand to All Dhaka": "সমগ্র ঢাকায় দেখুন",
    "Strict 20 km Only": "শুধু ২০ কিমির মধ্যে",
    "Search workshop name or street...": "ওয়ার্কশপের নাম বা এলাকা খুঁজুন...",
    "Sort: Nearest": "সাজান: সবচেয়ে কাছের",
    "Sort: Recommended": "সাজান: প্রস্তাবিত",
    "Sort: Highest Rated": "সাজান: সর্বোচ্চ রেটিং",
    "Sort: Most Reviewed": "সাজান: সর্বাধিক রিভিউ",
    "Sort: Lowest Est. Price": "সাজান: সর্বনিম্ন আনুমানিক খরচ",
    "No open workshops found matching your filters": "আপনার ফিল্টার অনুযায়ী কোনো খোলা ওয়ার্কশপ পাওয়া যায়নি",
    "Expand to All Dhaka Workshops": "ঢাকার সব ওয়ার্কশপ দেখুন",
    "Show All Workshops": "সব ওয়ার্কশপ দেখুন",
    "Choose Workshop": "ওয়ার্কশপ নির্বাচন করুন",
    "Details & Reviews": "বিস্তারিত ও রিভিউ",
    "Book Mechanic Now": "মেকানিক বুক করুন",
    "Back to Workshops": "ওয়ার্কশপে ফিরে যান",
    "Change Workshop": "ওয়ার্কশপ পরিবর্তন করুন",
    "Sending Request...": "অনুরোধ পাঠানো হচ্ছে...",
    "Your Full Name *": "আপনার পূর্ণ নাম *",
    "Bangladesh Mobile (013–019) *": "বাংলাদেশি মোবাইল (০১৩–০১৯) *",
    "Email (optional — for PDF/email receipt)": "ইমেইল (ঐচ্ছিক — পিডিএফ ও ইমেইল রশিদের জন্য)",
    "Optional Photo (Dashboard warning / leak)": "ঐচ্ছিক ছবি (ড্যাশবোর্ড সতর্কতা বা লিক)",
    "Preferred Service Date": "পছন্দের সার্ভিস তারিখ",
    "Preferred Time Window (8 AM – 11 PM)": "পছন্দের সময় (সকাল ৮টা – রাত ১১টা)",
    "Within 45–60 Mins": "৪৫–৬০ মিনিটের মধ্যে",
    "Morning (8 AM – 12 PM)": "সকাল (৮টা – ১২টা)",
    "Afternoon (12 PM – 5 PM)": "দুপুর ও বিকেল (১২টা – ৫টা)",
    "Evening (5 PM – 10 PM)": "সন্ধ্যা ও রাত (৫টা – ১০টা)",
    "SOS Priority Dispatch — Immediate Response Window Active": "এসওএস অগ্রাধিকার সেবা — তাৎক্ষণিক সাড়া সক্রিয়",
    "or continue with credentials": "অথবা লগইন তথ্য দিয়ে এগিয়ে যান",
    "Enter your mobile, Gmail, or username to continue.": "চালিয়ে যেতে আপনার মোবাইল নম্বর, জিমেইল বা ইউজারনেম লিখুন।",
    "Forgot password?": "পাসওয়ার্ড ভুলে গেছেন?",
    "Registered Gmail / Email OR Bangladesh mobile": "নিবন্ধিত জিমেইল / ইমেইল অথবা বাংলাদেশি মোবাইল নম্বর",
    "Send 6-Digit Email Code": "৬ সংখ্যার ইমেইল কোড পাঠান",
    "Enter your Gmail/email to receive a free 6-digit code automatically, or request a 15-minute code via WhatsApp using your mobile number.": "স্বয়ংক্রিয়ভাবে বিনামূল্যে ৬ সংখ্যার কোড পেতে জিমেইল/ইমেইল দিন, অথবা মোবাইল নম্বর দিয়ে হোয়াটসঅ্যাপে ১৫ মিনিটের কোড নিন।",
    "Email / Gmail (OTP)": "ইমেইল / জিমেইল (ওটিপি)",
    "Email Verification OTP (6 digits)": "ইমেইল যাচাইকরণ ওটিপি (৬ সংখ্যা)",
    "Send OTP": "ওটিপি পাঠান",
    "6-digit OTP": "৬ সংখ্যার ওটিপি",
    "At least 8 characters": "কমপক্ষে ৮ অক্ষর",
    "Enter password": "পাসওয়ার্ড লিখুন",
    "017XXXXXXXX or you@gmail.com": "017XXXXXXXX অথবা you@gmail.com",
    "you@gmail.com or 017XXXXXXXX": "you@gmail.com অথবা 017XXXXXXXX",
    "Enter your email above and click": "উপরে আপনার ইমেইল লিখে ক্লিক করুন",
    ", or use": ", অথবা ব্যবহার করুন",
    "Continue with Google": "গুগল দিয়ে এগিয়ে যান",
    "for 1-tap instant sign-up.": "এক ট্যাপে তাৎক্ষণিক নিবন্ধনের জন্য।",
    "SOS rescue, In-Home & In-Workshop bay booking": "এসওএস সহায়তা, বাসায় ও ওয়ার্কশপ বে বুকিং",
    "Digital garage with auto specs & oil reminders": "গাড়ির তথ্য ও অয়েল রিমাইন্ডারসহ ডিজিটাল গ্যারেজ",
    "Approved itemized quotes & 4-digit OTP closure": "অনুমোদিত কোটেশন ও ৪ সংখ্যার ওটিপিতে কাজ সমাপ্তি",
    "Honest garage charter · 8:00 AM – 11:00 PM": "স্বচ্ছ গ্যারেজ নীতিমালা · সকাল ৮:০০টা – রাত ১১:০০টা",
    "Every repair quote is reviewed and approved by you before repair work begins.": "মেরামত কাজ শুরু হওয়ার আগে প্রতিটি কোটেশন আপনার অনুমোদন অনুযায়ী নির্ধারিত হয়।",
    "01 Request": "০১ অনুরোধ",
    "02 Inspect": "০২ পরীক্ষা",
    "03 Approve": "০৩ অনুমোদন",
    "04 OTP": "০৪ ওটিপি",
    "Customer:": "গ্রাহক:",
    "Saved vehicles, bookings, quotes & invoices": "সংরক্ষিত গাড়ি, বুকিং, কোটেশন ও ইনভয়েস",
    "Workshop:": "ওয়ার্কশপ:",
    "Nearby requests, itemized quotes & repairs": "কাছাকাছি অনুরোধ, বিস্তারিত কোটেশন ও মেরামত",
    "In-Home Parking Service": "বাসায় পার্কিং সার্ভিস",
    "In-Workshop Bay Service": "ওয়ার্কশপ বে সার্ভিস",
    "Register with Bangladesh mobile and Email OTP to save vehicles & book faster.": "গাড়ি সংরক্ষণ ও দ্রুত বুকিংয়ের জন্য বাংলাদেশি মোবাইল ও ইমেইল ওটিপি দিয়ে নিবন্ধন করুন।",
    "Operating Hours: 8:00 AM – 11:00 PM · Open across verified workshop locations": "সেবার সময়: সকাল ৮:০০টা – রাত ১১:০০টা · সকল যাচাইকৃত ওয়ার্কশপ এলাকায় চালু",
    "Verified local workshops | 8:00 AM – 11:00 PM": "যাচাইকৃত স্থানীয় ওয়ার্কশপ | সকাল ৮:০০টা – রাত ১১:০০টা",
    "All areas": "সকল এলাকা",
    "Open workshop search": "উন্মুক্ত ওয়ার্কশপ অনুসন্ধান",
    "Your service area": "আপনার সেবার এলাকা",
    "e.g. Mirpur, Uttara, Bashundhara": "যেমন: মিরপুর, উত্তরা, বসুন্ধরা",
    "Choose your workshop directly": "সরাসরি আপনার পছন্দের ওয়ার্কশপ বেছে নিন",
    "8:00 AM – 11:00 PM · Verified local garages": "সকাল ৮:০০টা – রাত ১১:০০টা · যাচাইকৃত স্থানীয় গ্যারেজ",
    "Service Area / City": "সেবার এলাকা / শহর",
    "Default Service Area": "প্রধান সেবার এলাকা",
    "Service Area *": "সেবার এলাকা *",
    "Service area": "সেবার এলাকা",
    "Verified workshops": "যাচাইকৃত ওয়ার্কশপসমূহ",
    "All garages": "সকল গ্যারেজ",
    "Open now": "এখন খোলা",
    "Listed": "তালিকাভুক্ত",
    "Details": "বিস্তারিত",
    "Book": "বুক করুন",
    "Partner garages appear here as workshops complete verification": "ওয়ার্কশপ যাচাই সম্পন্ন হলে পার্টনার গ্যারেজগুলো এখানে প্রদর্শিত হবে",
    "Own a car or motorcycle garage? List your workshop at zero cost to receive direct customer bookings.": "আপনার কি গাড়ি বা মোটরসাইকেলের গ্যারেজ আছে? সরাসরি গ্রাহকদের বুকিং পেতে বিনামূল্যে তালিকাভুক্ত করুন।",
    "List your workshop": "ওয়ার্কশপ যুক্ত করুন",
    "No verified workshops match this filter": "এই ফিল্টারে কোনো যাচাইকৃত ওয়ার্কশপ পাওয়া যায়নি",
    "Show all garages": "সকল গ্যারেজ দেখুন",
    "How MECH protects every repair": "মেক যেভাবে প্রতিটি মেরামতে সুরক্ষা দেয়",
    "Pick your workshop": "ওয়ার্কশপ বেছে নিন",
    "Inspection & photos": "পরীক্ষা ও ছবি",
    "Written quote consent": "লিখিত কোটেশন সম্মতি",
    "4-digit OTP closure": "৪-সংখ্যার ওটিপি সমাপ্তি",
    "You choose the garage — never a blind mechanic dispatch": "অজানা মেকানিক পাঠানো নয় — আপনি নিজেই গ্যারেজ বেছে নেবেন",
    "Compare verified car and motorcycle workshops by service mode, distance, genuine completed-job ratings, and inspection fees before sending a request.": "অনুরোধ পাঠানোর আগে সেবার ধরন, দূরত্ব, সম্পন্ন কাজের প্রকৃত রেটিং ও পরীক্ষার ফি দেখে যাচাইকৃত গ্যারেজ তুলনা করুন।",
    "Structured diagnosis & handover evidence before repair": "মেরামতের আগে কাঠামোগত রোগ নির্ণয় ও হস্তান্তরের প্রমাণ",
    "For unknown symptoms or bay drop-offs, the workshop logs odometer, fuel level, before-work photos, and root-cause findings into your booking timeline.": "অজানা সমস্যা বা ওয়ার্কশপে গাড়ি রাখার সময় ওডোমিটার, জ্বালানির মাত্রা, কাজের আগের ছবি ও মূল কারণ আপনার টাইমলাইনে যুক্ত হয়।",
    "No extra parts or labour start without your approval": "আপনার অনুমোদন ছাড়া কোনো অতিরিক্ত যন্ত্রাংশ বা শ্রম যোগ হবে না",
    "Every revised estimate creates an immutable version showing previous vs proposed line items. Approve or decline right from your phone.": "সংশোধিত প্রতিটি কোটেশনে পূর্ববর্তী ও প্রস্তাবিত খরচের স্পষ্ট তুলনা থাকে। আপনার ফোন থেকেই অনুমোদন বা বাতিল করুন।",
    "The job closes only when you hand over your 4-digit OTP": "আপনি ৪-সংখ্যার ওটিপি দিলেই কেবল কাজ সম্পন্ন হিসেবে বন্ধ হবে",
    "Your secret completion code stays on your tracking screen. The workshop cannot mark the repair finished until you inspect the vehicle and share the code.": "আপনার গোপন কোড ট্র্যাকিং স্ক্রিনে সংরক্ষিত থাকে। গাড়ি বুঝে নিয়ে কোড না দেওয়া পর্যন্ত ওয়ার্কশপ কাজ সমাপ্ত করতে পারবে না।",
    "Sample completion keycaps": "নমুনা সমাপ্তি ওটিপি",
    "Handover code": "হস্তান্তর কোড",
    "Preliminary inspection selected": "প্রাথমিক পরীক্ষা নির্বাচিত",
    "Next: Location": "পরবর্তী: অবস্থান",
    "Customer 4-digit completion OTP": "গ্রাহকের ৪-সংখ্যার সমাপ্তি ওটিপি",
    "Share this code with the workshop only after inspecting your completed vehicle": "গাড়ির কাজ ভালোভাবে বুঝে নেওয়ার পরই কেবল এই কোডটি ওয়ার্কশপকে দিন",
    "Sign in to manage bookings, saved vehicles, workshop quotes, and verified repairs.": "বুকিং, সংরক্ষিত গাড়ি, কোটেশন ও যাচাইকৃত মেরামত পরিচালনা করতে সাইন ইন করুন।",
    "New": "নতুন",
    "Bay": "বে",
    "Direct selection": "সরাসরি নির্বাচন",
    "SOS · In-Home · Workshop Bay": "এসওএস · বাসায় ভিজিট · ওয়ার্কশপ বে",
    "Switch to another garage in 1 tap if a shop is busy": "কোনো গ্যারেজ ব্যস্ত থাকলে এক ক্লিকেই অন্য গ্যারেজে যান",
    "Recorded in work history": "কাজের ইতিহাসে সংরক্ষিত",
    "Before & after photo archive": "কাজের আগে ও পরের ছবির আর্কাইভ",
    "Protected media visible only to you and your chosen shop": "সুরক্ষিত ছবি শুধুমাত্র আপনি ও আপনার নির্বাচিত ওয়ার্কশপ দেখতে পাবেন",
    "Previously approved": "পূর্বে অনুমোদিত",
    "Same total": "একই মোট বিল"
  };

  const origTextMap = new WeakMap();
  const origPlaceholderMap = new WeakMap();
  let currentLang = localStorage.getItem(STORAGE_KEY) === "bn" ? "bn" : "en";
  let isApplying = false;

  function translateStr(raw, lang) {
    if (!raw || typeof raw !== "string") return raw;
    const trimmed = raw.trim();
    if (!trimmed) return raw;
    if (lang === "en") return raw;
    if (EN_TO_BN[trimmed]) {
      return raw.replace(trimmed, EN_TO_BN[trimmed]);
    }
    const norm = trimmed.replace(/\s+/g, " ");
    if (norm !== trimmed && EN_TO_BN[norm]) {
      return raw.replace(trimmed, EN_TO_BN[norm]);
    }
    // Dynamic patterns (zero mixed EN+BN)
    const toBnDigits = (s) => String(s).replace(/\d/g, (d) => "০১২৩৪৫৬৭৮৯"[Number(d)]);
    const wMatch = trimmed.match(/^(\d+)-day warranty$/i);
    if (wMatch) {
      return raw.replace(trimmed, `${toBnDigits(wMatch[1])} দিনের ওয়ারেন্টি`);
    }
    const cMatch = trimmed.match(/^(\d+)\s+completed$/i);
    if (cMatch) {
      return raw.replace(trimmed, `${toBnDigits(cMatch[1])}টি সম্পন্ন`);
    }
    const fvMatch = trimmed.match(/^(\d+)\s+free visit\(s\) left this month$/i);
    if (fvMatch) {
      return raw.replace(trimmed, `এই মাসে ${toBnDigits(fvMatch[1])}টি ফ্রি ভিজিট বাকি`);
    }
    const mpMatch = trimmed.match(/^My portal \((.+)\)$/i);
    if (mpMatch) {
      return raw.replace(trimmed, `আমার পোর্টাল (${mpMatch[1]})`);
    }
    const regMatch = trimmed.match(/^(\d+)\s+registered$/i);
    if (regMatch) {
      return raw.replace(trimmed, `${toBnDigits(regMatch[1])}টি নিবন্ধিত`);
    }
    const bayMatch = trimmed.match(/^Bay check\s+৳([\d,]+)$/i);
    if (bayMatch) {
      return raw.replace(trimmed, `বে পরীক্ষা ৳${toBnDigits(bayMatch[1])}`);
    }
    const propMatch = trimmed.match(/^Proposed V(\d+)$/i);
    if (propMatch) {
      return raw.replace(trimmed, `প্রস্তাবিত সংস্করণ ${toBnDigits(propMatch[1])}`);
    }
    const chgMatch = trimmed.match(/^\+৳([\d,]+)\s+change$/i);
    if (chgMatch) {
      return raw.replace(trimmed, `+৳${toBnDigits(chgMatch[1])} পরিবর্তন`);
    }
    const issMatch = trimmed.match(/^(\d+)\s+issue\(s\)\s+selected$/i);
    if (issMatch) {
      return raw.replace(trimmed, `${toBnDigits(issMatch[1])}টি সমস্যা নির্বাচিত`);
    }
    const estMatch = trimmed.match(/^Approx\.\s+estimate:\s+৳([\d,]+)$/i);
    if (estMatch) {
      return raw.replace(trimmed, `আনুমানিক খরচ: ৳${toBnDigits(estMatch[1])}`);
    }
    return raw;
  }

  function walkAndApply(root, lang) {
    if (!root) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    let node;
    while ((node = walker.nextNode())) {
      const parent = node.parentElement;
      if (!parent) continue;
      const tag = parent.tagName;
      if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT") continue;
      if (parent.closest("[data-i18n-skip='1']")) continue;

      if (!origTextMap.has(node)) {
        origTextMap.set(node, node.nodeValue);
      }
      const orig = origTextMap.get(node);
      const next = lang === "bn" ? translateStr(orig, "bn") : orig;
      if (node.nodeValue !== next) {
        node.nodeValue = next;
      }
    }

    root.querySelectorAll("input[placeholder], textarea[placeholder]").forEach((el) => {
      if (!origPlaceholderMap.has(el)) {
        origPlaceholderMap.set(el, el.getAttribute("placeholder") || "");
      }
      const origPh = origPlaceholderMap.get(el);
      const nextPh = lang === "bn" ? translateStr(origPh, "bn") : origPh;
      if (el.getAttribute("placeholder") !== nextPh) {
        el.setAttribute("placeholder", nextPh);
      }
    });
  }

  function updateToggleUI() {
    document.querySelectorAll(".lang-switch-btn").forEach((btn) => {
      const isBn = currentLang === "bn";
      btn.querySelectorAll("[data-lang-opt]").forEach((pill) => {
        pill.classList.toggle("active", pill.dataset.langOpt === currentLang);
      });
      btn.setAttribute("aria-label", isBn ? "Switch to English" : "বাংলায় দেখুন");
    });
  }

  function applyLanguage(lang, emitEvent) {
    currentLang = lang === "bn" ? "bn" : "en";
    localStorage.setItem(STORAGE_KEY, currentLang);
    document.documentElement.lang = currentLang;
    document.body.classList.toggle("lang-bn", currentLang === "bn");
    document.body.classList.toggle("lang-en", currentLang === "en");

    isApplying = true;
    try {
      walkAndApply(document.body, currentLang);
      updateToggleUI();
    } finally {
      isApplying = false;
    }

    if (emitEvent) {
      window.dispatchEvent(new CustomEvent("mech:langchange", { detail: { lang: currentLang } }));
    }
  }

  function injectLangToggle() {
    const targets = document.querySelectorAll(".nav-actions, #authLangSlot");
    targets.forEach((container) => {
      if (container.querySelector(".lang-switch-btn")) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "lang-switch-btn";
      btn.setAttribute("data-i18n-skip", "1");
      btn.innerHTML = `<span class="lang-opt" data-lang-opt="en">EN</span><span class="lang-opt" data-lang-opt="bn">বাংলা</span>`;
      btn.addEventListener("click", () => {
        applyLanguage(currentLang === "en" ? "bn" : "en", true);
      });
      container.prepend(btn);
    });
    updateToggleUI();
  }

  function initI18n() {
    injectLangToggle();
    applyLanguage(currentLang, false);

    // Translate synchronously inside MutationObserver microtask (BEFORE browser paint -> zero English blink!)
    const mo = new MutationObserver((mutations) => {
      if (isApplying) return;
      isApplying = true;
      try {
        injectLangToggle();
        if (currentLang === "bn") {
          for (const m of mutations) {
            if (m.type === "childList") {
              m.addedNodes.forEach((n) => {
                if (n.nodeType === 1) walkAndApply(n, currentLang);
              });
            }
          }
          walkAndApply(document.body, currentLang);
        }
        updateToggleUI();
      } finally {
        isApplying = false;
      }
    });
    mo.observe(document.body, { childList: true, subtree: true });

    window.addEventListener("pageshow", () => {
      const stored = localStorage.getItem(STORAGE_KEY) === "bn" ? "bn" : "en";
      if (stored !== currentLang) {
        applyLanguage(stored, false);
      }
    });
  }

  window.MECH_I18N = {
    getLang: () => currentLang,
    setLang: (l) => applyLanguage(l, true),
    t: (s) => translateStr(s, currentLang),
    apply: () => applyLanguage(currentLang, false),
  };

  function activateAsyncFonts() {
    document.querySelectorAll("link[data-async-font]").forEach((l) => {
      if (l.media !== "all") l.media = "all";
    });
  }

  activateAsyncFonts();

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      activateAsyncFonts();
      initI18n();
    });
  } else {
    initI18n();
  }
})();
