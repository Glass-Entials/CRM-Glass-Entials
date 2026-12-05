"""
utils/india_cities.py
Comprehensive curated dataset of Indian cities & towns across all States and Union Territories,
with case-insensitive canonicalization, deduplication, and ranked autosuggestion search.
"""
import re
from typing import Dict, List, Optional, Tuple


# Curated dataset covering metros, state capitals, Tier-1/2/3 cities,
# district headquarters, and major industrial/glass/construction hubs across India.
_RAW_INDIA_CITIES: List[Tuple[str, str]] = [
    # Andhra Pradesh
    ("Visakhapatnam", "Andhra Pradesh"),
    ("Vijayawada", "Andhra Pradesh"),
    ("Guntur", "Andhra Pradesh"),
    ("Nellore", "Andhra Pradesh"),
    ("Kurnool", "Andhra Pradesh"),
    ("Rajahmundry", "Andhra Pradesh"),
    ("Kakinada", "Andhra Pradesh"),
    ("Tirupati", "Andhra Pradesh"),
    ("Kadapa", "Andhra Pradesh"),
    ("Anantapur", "Andhra Pradesh"),
    ("Vizianagaram", "Andhra Pradesh"),
    ("Eluru", "Andhra Pradesh"),
    ("Ongole", "Andhra Pradesh"),
    ("Nandyal", "Andhra Pradesh"),
    ("Machilipatnam", "Andhra Pradesh"),
    ("Adoni", "Andhra Pradesh"),
    ("Tenali", "Andhra Pradesh"),
    ("Chittoor", "Andhra Pradesh"),
    ("Hindupur", "Andhra Pradesh"),
    ("Proddatur", "Andhra Pradesh"),
    ("Bhimavaram", "Andhra Pradesh"),
    ("Madanapalle", "Andhra Pradesh"),
    ("Guntakal", "Andhra Pradesh"),
    ("Srikakulam", "Andhra Pradesh"),
    ("Dharmavaram", "Andhra Pradesh"),
    ("Gudivada", "Andhra Pradesh"),
    ("Narasaraopet", "Andhra Pradesh"),
    ("Tadipatri", "Andhra Pradesh"),
    ("Amaravati", "Andhra Pradesh"),
    ("Sri City", "Andhra Pradesh"),

    # Arunachal Pradesh
    ("Itanagar", "Arunachal Pradesh"),
    ("Naharlagun", "Arunachal Pradesh"),
    ("Pasighat", "Arunachal Pradesh"),
    ("Tawang", "Arunachal Pradesh"),
    ("Ziro", "Arunachal Pradesh"),
    ("Bomdila", "Arunachal Pradesh"),
    ("Tezu", "Arunachal Pradesh"),
    ("Roing", "Arunachal Pradesh"),

    # Assam
    ("Guwahati", "Assam"),
    ("Silchar", "Assam"),
    ("Dibrugarh", "Assam"),
    ("Jorhat", "Assam"),
    ("Nagaon", "Assam"),
    ("Tinsukia", "Assam"),
    ("Tezpur", "Assam"),
    ("Bongaigaon", "Assam"),
    ("Dhubri", "Assam"),
    ("Diphu", "Assam"),
    ("North Lakhimpur", "Assam"),
    ("Karimganj", "Assam"),
    ("Sivasagar", "Assam"),
    ("Goalpara", "Assam"),
    ("Barpeta", "Assam"),
    ("Golaghat", "Assam"),
    ("Hailakandi", "Assam"),

    # Bihar
    ("Patna", "Bihar"),
    ("Gaya", "Bihar"),
    ("Bhagalpur", "Bihar"),
    ("Muzaffarpur", "Bihar"),
    ("Purnia", "Bihar"),
    ("Darbhanga", "Bihar"),
    ("Bihar Sharif", "Bihar"),
    ("Arrah", "Bihar"),
    ("Begusarai", "Bihar"),
    ("Katihar", "Bihar"),
    ("Munger", "Bihar"),
    ("Chhapra", "Bihar"),
    ("Danapur", "Bihar"),
    ("Bettiah", "Bihar"),
    ("Saharsa", "Bihar"),
    ("Sasaram", "Bihar"),
    ("Hajipur", "Bihar"),
    ("Dehri", "Bihar"),
    ("Siwan", "Bihar"),
    ("Motihari", "Bihar"),
    ("Nawada", "Bihar"),
    ("Bagaha", "Bihar"),
    ("Buxar", "Bihar"),
    ("Kishanganj", "Bihar"),
    ("Sitamarhi", "Bihar"),
    ("Jehanabad", "Bihar"),
    ("Samastipur", "Bihar"),
    ("Madhubani", "Bihar"),

    # Chhattisgarh
    ("Raipur", "Chhattisgarh"),
    ("Bhilai", "Chhattisgarh"),
    ("Bilaspur", "Chhattisgarh"),
    ("Korba", "Chhattisgarh"),
    ("Durg", "Chhattisgarh"),
    ("Rajnandgaon", "Chhattisgarh"),
    ("Raigarh", "Chhattisgarh"),
    ("Jagdalpur", "Chhattisgarh"),
    ("Ambikapur", "Chhattisgarh"),
    ("Dhamtari", "Chhattisgarh"),
    ("Chirmiri", "Chhattisgarh"),
    ("Mahasamund", "Chhattisgarh"),
    ("Kanker", "Chhattisgarh"),
    ("Janjgir", "Chhattisgarh"),

    # Goa
    ("Panaji", "Goa"),
    ("Margao", "Goa"),
    ("Vasco da Gama", "Goa"),
    ("Mapusa", "Goa"),
    ("Ponda", "Goa"),
    ("Bicholim", "Goa"),
    ("Curchorem", "Goa"),

    # Gujarat
    ("Ahmedabad", "Gujarat"),
    ("Surat", "Gujarat"),
    ("Vadodara", "Gujarat"),
    ("Rajkot", "Gujarat"),
    ("Bhavnagar", "Gujarat"),
    ("Jamnagar", "Gujarat"),
    ("Junagadh", "Gujarat"),
    ("Gandhinagar", "Gujarat"),
    ("Gandhidham", "Gujarat"),
    ("Anand", "Gujarat"),
    ("Navsari", "Gujarat"),
    ("Morbi", "Gujarat"),
    ("Nadiad", "Gujarat"),
    ("Surendranagar", "Gujarat"),
    ("Bharuch", "Gujarat"),
    ("Mehsana", "Gujarat"),
    ("Bhuj", "Gujarat"),
    ("Porbandar", "Gujarat"),
    ("Palanpur", "Gujarat"),
    ("Valsad", "Gujarat"),
    ("Vapi", "Gujarat"),
    ("Gondal", "Gujarat"),
    ("Veraval", "Gujarat"),
    ("Godhra", "Gujarat"),
    ("Patan", "Gujarat"),
    ("Kalol", "Gujarat"),
    ("Dahod", "Gujarat"),
    ("Botad", "Gujarat"),
    ("Amreli", "Gujarat"),
    ("Deesa", "Gujarat"),
    ("Jetpur", "Gujarat"),
    ("Ankleshwar", "Gujarat"),
    ("Sanand", "Gujarat"),
    ("Halol", "Gujarat"),
    ("Mundra", "Gujarat"),
    ("Dahej", "Gujarat"),
    ("Dholera", "Gujarat"),
    ("Himatnagar", "Gujarat"),
    ("Modasa", "Gujarat"),
    ("Kadi", "Gujarat"),
    ("Visnagar", "Gujarat"),
    ("Unjha", "Gujarat"),
    ("Sidhpur", "Gujarat"),
    ("Khambhat", "Gujarat"),
    ("Borsad", "Gujarat"),
    ("Petlad", "Gujarat"),
    ("Bardoli", "Gujarat"),
    ("Bilimora", "Gujarat"),
    ("Vyara", "Gujarat"),
    ("Chikhli", "Gujarat"),
    ("Dhoraji", "Gujarat"),
    ("Wankaner", "Gujarat"),
    ("Keshod", "Gujarat"),
    ("Dwarka", "Gujarat"),
    ("Anjar", "Gujarat"),
    ("Mandvi", "Gujarat"),
    ("Chhatral", "Gujarat"),
    ("Bavla", "Gujarat"),

    # Haryana
    ("Faridabad", "Haryana"),
    ("Gurugram", "Haryana"),
    ("Panipat", "Haryana"),
    ("Ambala", "Haryana"),
    ("Yamunanagar", "Haryana"),
    ("Rohtak", "Haryana"),
    ("Hisar", "Haryana"),
    ("Karnal", "Haryana"),
    ("Sonipat", "Haryana"),
    ("Panchkula", "Haryana"),
    ("Bhiwani", "Haryana"),
    ("Sirsa", "Haryana"),
    ("Bahadurgarh", "Haryana"),
    ("Jind", "Haryana"),
    ("Thanesar", "Haryana"),
    ("Kaithal", "Haryana"),
    ("Rewari", "Haryana"),
    ("Palwal", "Haryana"),
    ("Manesar", "Haryana"),
    ("Bawal", "Haryana"),
    ("Dharuhera", "Haryana"),
    ("Jhajjar", "Haryana"),
    ("Fatehabad", "Haryana"),
    ("Kurukshetra", "Haryana"),

    # Himachal Pradesh
    ("Shimla", "Himachal Pradesh"),
    ("Dharamshala", "Himachal Pradesh"),
    ("Solan", "Himachal Pradesh"),
    ("Mandi", "Himachal Pradesh"),
    ("Palampur", "Himachal Pradesh"),
    ("Baddi", "Himachal Pradesh"),
    ("Nahan", "Himachal Pradesh"),
    ("Paonta Sahib", "Himachal Pradesh"),
    ("Sundarnagar", "Himachal Pradesh"),
    ("Kullu", "Himachal Pradesh"),
    ("Manali", "Himachal Pradesh"),
    ("Hamirpur", "Himachal Pradesh"),
    ("Una", "Himachal Pradesh"),
    ("Chamba", "Himachal Pradesh"),
    ("Parwanoo", "Himachal Pradesh"),

    # Jharkhand
    ("Ranchi", "Jharkhand"),
    ("Jamshedpur", "Jharkhand"),
    ("Dhanbad", "Jharkhand"),
    ("Bokaro Steel City", "Jharkhand"),
    ("Deoghar", "Jharkhand"),
    ("Phusro", "Jharkhand"),
    ("Hazaribagh", "Jharkhand"),
    ("Giridih", "Jharkhand"),
    ("Ramgarh", "Jharkhand"),
    ("Medininagar", "Jharkhand"),
    ("Chirkunda", "Jharkhand"),
    ("Chaibasa", "Jharkhand"),
    ("Dumka", "Jharkhand"),
    ("Adityapur", "Jharkhand"),

    # Karnataka
    ("Bengaluru", "Karnataka"),
    ("Mysuru", "Karnataka"),
    ("Hubballi", "Karnataka"),
    ("Dharwad", "Karnataka"),
    ("Mangaluru", "Karnataka"),
    ("Belagavi", "Karnataka"),
    ("Kalaburagi", "Karnataka"),
    ("Davanagere", "Karnataka"),
    ("Ballari", "Karnataka"),
    ("Vijayapura", "Karnataka"),
    ("Shivamogga", "Karnataka"),
    ("Tumakuru", "Karnataka"),
    ("Raichur", "Karnataka"),
    ("Bidar", "Karnataka"),
    ("Hosapete", "Karnataka"),
    ("Gadag", "Karnataka"),
    ("Udupi", "Karnataka"),
    ("Hassan", "Karnataka"),
    ("Bhadravati", "Karnataka"),
    ("Chitradurga", "Karnataka"),
    ("Kolar", "Karnataka"),
    ("Mandya", "Karnataka"),
    ("Chikkamagaluru", "Karnataka"),
    ("Bagalkot", "Karnataka"),
    ("Ranebennur", "Karnataka"),
    ("Karwar", "Karnataka"),
    ("Hosur Road", "Karnataka"),
    ("Peenya", "Karnataka"),

    # Kerala
    ("Thiruvananthapuram", "Kerala"),
    ("Kochi", "Kerala"),
    ("Kozhikode", "Kerala"),
    ("Kollam", "Kerala"),
    ("Thrissur", "Kerala"),
    ("Alappuzha", "Kerala"),
    ("Palakkad", "Kerala"),
    ("Malappuram", "Kerala"),
    ("Kannur", "Kerala"),
    ("Kottayam", "Kerala"),
    ("Kasaragod", "Kerala"),
    ("Pathanamthitta", "Kerala"),
    ("Idukki", "Kerala"),
    ("Thalassery", "Kerala"),
    ("Manjeri", "Kerala"),
    ("Tirur", "Kerala"),
    ("Angamaly", "Kerala"),
    ("Aluva", "Kerala"),

    # Madhya Pradesh
    ("Indore", "Madhya Pradesh"),
    ("Bhopal", "Madhya Pradesh"),
    ("Jabalpur", "Madhya Pradesh"),
    ("Gwalior", "Madhya Pradesh"),
    ("Ujjain", "Madhya Pradesh"),
    ("Sagar", "Madhya Pradesh"),
    ("Dewas", "Madhya Pradesh"),
    ("Satna", "Madhya Pradesh"),
    ("Ratlam", "Madhya Pradesh"),
    ("Rewa", "Madhya Pradesh"),
    ("Murwara", "Madhya Pradesh"),
    ("Singrauli", "Madhya Pradesh"),
    ("Burhanpur", "Madhya Pradesh"),
    ("Khandwa", "Madhya Pradesh"),
    ("Bhind", "Madhya Pradesh"),
    ("Chhindwara", "Madhya Pradesh"),
    ("Guna", "Madhya Pradesh"),
    ("Shivpuri", "Madhya Pradesh"),
    ("Vidisha", "Madhya Pradesh"),
    ("Chhatarpur", "Madhya Pradesh"),
    ("Damoh", "Madhya Pradesh"),
    ("Mandsaur", "Madhya Pradesh"),
    ("Khargone", "Madhya Pradesh"),
    ("Neemuch", "Madhya Pradesh"),
    ("Pithampur", "Madhya Pradesh"),
    ("Itarsi", "Madhya Pradesh"),
    ("Sehore", "Madhya Pradesh"),
    ("Hoshangabad", "Madhya Pradesh"),
    ("Katni", "Madhya Pradesh"),

    # Maharashtra
    ("Mumbai", "Maharashtra"),
    ("Pune", "Maharashtra"),
    ("Nagpur", "Maharashtra"),
    ("Thane", "Maharashtra"),
    ("Pimpri-Chinchwad", "Maharashtra"),
    ("Nashik", "Maharashtra"),
    ("Kalyan-Dombivli", "Maharashtra"),
    ("Vasai-Virar", "Maharashtra"),
    ("Chhatrapati Sambhajinagar", "Maharashtra"),
    ("Aurangabad", "Maharashtra"),
    ("Navi Mumbai", "Maharashtra"),
    ("Solapur", "Maharashtra"),
    ("Mira-Bhayandar", "Maharashtra"),
    ("Bhiwandi", "Maharashtra"),
    ("Amravati", "Maharashtra"),
    ("Nanded", "Maharashtra"),
    ("Kolhapur", "Maharashtra"),
    ("Ulhasnagar", "Maharashtra"),
    ("Sangli", "Maharashtra"),
    ("Malegaon", "Maharashtra"),
    ("Jalgaon", "Maharashtra"),
    ("Akola", "Maharashtra"),
    ("Latur", "Maharashtra"),
    ("Dhule", "Maharashtra"),
    ("Ahmednagar", "Maharashtra"),
    ("Chandrapur", "Maharashtra"),
    ("Parbhani", "Maharashtra"),
    ("Ichalkaranji", "Maharashtra"),
    ("Jalna", "Maharashtra"),
    ("Ambarnath", "Maharashtra"),
    ("Panvel", "Maharashtra"),
    ("Badlapur", "Maharashtra"),
    ("Satara", "Maharashtra"),
    ("Beed", "Maharashtra"),
    ("Yavatmal", "Maharashtra"),
    ("Gondia", "Maharashtra"),
    ("Barshi", "Maharashtra"),
    ("Achalpur", "Maharashtra"),
    ("Osmanabad", "Maharashtra"),
    ("Wardha", "Maharashtra"),
    ("Udgir", "Maharashtra"),
    ("Hinganghat", "Maharashtra"),
    ("Ratnagiri", "Maharashtra"),
    ("Palghar", "Maharashtra"),
    ("Boisar", "Maharashtra"),
    ("Chakan", "Maharashtra"),
    ("Ranjangaon", "Maharashtra"),
    ("Talegaon Dabhade", "Maharashtra"),
    ("Taloja", "Maharashtra"),
    ("Baramati", "Maharashtra"),
    ("Alibag", "Maharashtra"),
    ("Lonavala", "Maharashtra"),
    ("Karad", "Maharashtra"),

    # Manipur
    ("Imphal", "Manipur"),
    ("Thoubal", "Manipur"),
    ("Bishnupur", "Manipur"),
    ("Churachandpur", "Manipur"),
    ("Kakching", "Manipur"),

    # Meghalaya
    ("Shillong", "Meghalaya"),
    ("Tura", "Meghalaya"),
    ("Jowai", "Meghalaya"),
    ("Nongpoh", "Meghalaya"),

    # Mizoram
    ("Aizawl", "Mizoram"),
    ("Lunglei", "Mizoram"),
    ("Champhai", "Mizoram"),
    ("Serchhip", "Mizoram"),

    # Nagaland
    ("Kohima", "Nagaland"),
    ("Dimapur", "Nagaland"),
    ("Mokokchung", "Nagaland"),
    ("Tuensang", "Nagaland"),
    ("Wokha", "Nagaland"),

    # Odisha
    ("Bhubaneswar", "Odisha"),
    ("Cuttack", "Odisha"),
    ("Rourkela", "Odisha"),
    ("Berhampur", "Odisha"),
    ("Sambalpur", "Odisha"),
    ("Puri", "Odisha"),
    ("Balasore", "Odisha"),
    ("Bhadrak", "Odisha"),
    ("Baripada", "Odisha"),
    ("Jharsuguda", "Odisha"),
    ("Jeypore", "Odisha"),
    ("Angul", "Odisha"),
    ("Paradip", "Odisha"),
    ("Rayagada", "Odisha"),
    ("Bargarh", "Odisha"),

    # Punjab
    ("Ludhiana", "Punjab"),
    ("Amritsar", "Punjab"),
    ("Jalandhar", "Punjab"),
    ("Patiala", "Punjab"),
    ("Bathinda", "Punjab"),
    ("Mohali", "Punjab"),
    ("Hoshiarpur", "Punjab"),
    ("Batala", "Punjab"),
    ("Pathankot", "Punjab"),
    ("Moga", "Punjab"),
    ("Abohar", "Punjab"),
    ("Malerkotla", "Punjab"),
    ("Khanna", "Punjab"),
    ("Phagwara", "Punjab"),
    ("Muktsar", "Punjab"),
    ("Barnala", "Punjab"),
    ("Rajpura", "Punjab"),
    ("Firozpur", "Punjab"),
    ("Kapurthala", "Punjab"),
    ("Zirakpur", "Punjab"),
    ("Mandi Gobindgarh", "Punjab"),
    ("Sangrur", "Punjab"),

    # Rajasthan
    ("Jaipur", "Rajasthan"),
    ("Jodhpur", "Rajasthan"),
    ("Kota", "Rajasthan"),
    ("Bikaner", "Rajasthan"),
    ("Ajmer", "Rajasthan"),
    ("Udaipur", "Rajasthan"),
    ("Bhilwara", "Rajasthan"),
    ("Alwar", "Rajasthan"),
    ("Bharatpur", "Rajasthan"),
    ("Sikar", "Rajasthan"),
    ("Pali", "Rajasthan"),
    ("Sri Ganganagar", "Rajasthan"),
    ("Tonk", "Rajasthan"),
    ("Kishangarh", "Rajasthan"),
    ("Beawar", "Rajasthan"),
    ("Hanumangarh", "Rajasthan"),
    ("Dholpur", "Rajasthan"),
    ("Gangapur City", "Rajasthan"),
    ("Sawai Madhopur", "Rajasthan"),
    ("Churu", "Rajasthan"),
    ("Jhunjhunu", "Rajasthan"),
    ("Baran", "Rajasthan"),
    ("Chittorgarh", "Rajasthan"),
    ("Nagaur", "Rajasthan"),
    ("Bundi", "Rajasthan"),
    ("Bhiwadi", "Rajasthan"),
    ("Neemrana", "Rajasthan"),
    ("Banswara", "Rajasthan"),
    ("Barmer", "Rajasthan"),
    ("Jaisalmer", "Rajasthan"),
    ("Mount Abu", "Rajasthan"),
    ("Abu Road", "Rajasthan"),

    # Sikkim
    ("Gangtok", "Sikkim"),
    ("Namchi", "Sikkim"),
    ("Gyalshing", "Sikkim"),
    ("Mangan", "Sikkim"),
    ("Rangpo", "Sikkim"),

    # Tamil Nadu
    ("Chennai", "Tamil Nadu"),
    ("Coimbatore", "Tamil Nadu"),
    ("Madurai", "Tamil Nadu"),
    ("Tiruchirappalli", "Tamil Nadu"),
    ("Salem", "Tamil Nadu"),
    ("Tirunelveli", "Tamil Nadu"),
    ("Tiruppur", "Tamil Nadu"),
    ("Vellore", "Tamil Nadu"),
    ("Erode", "Tamil Nadu"),
    ("Thoothukudi", "Tamil Nadu"),
    ("Dindigul", "Tamil Nadu"),
    ("Thanjavur", "Tamil Nadu"),
    ("Ranipet", "Tamil Nadu"),
    ("Sivakasi", "Tamil Nadu"),
    ("Karur", "Tamil Nadu"),
    ("Udhagamandalam", "Tamil Nadu"),
    ("Hosur", "Tamil Nadu"),
    ("Nagercoil", "Tamil Nadu"),
    ("Kanchipuram", "Tamil Nadu"),
    ("Kumarapalayam", "Tamil Nadu"),
    ("Karaikkudi", "Tamil Nadu"),
    ("Neyveli", "Tamil Nadu"),
    ("Cuddalore", "Tamil Nadu"),
    ("Kumbakonam", "Tamil Nadu"),
    ("Tiruvannamalai", "Tamil Nadu"),
    ("Pollachi", "Tamil Nadu"),
    ("Rajapalayam", "Tamil Nadu"),
    ("Gudiyatham", "Tamil Nadu"),
    ("Ambur", "Tamil Nadu"),
    ("Sriperumbudur", "Tamil Nadu"),
    ("Oragadam", "Tamil Nadu"),
    ("Tambaram", "Tamil Nadu"),
    ("Avadi", "Tamil Nadu"),
    ("Namakkal", "Tamil Nadu"),
    ("Krishnagiri", "Tamil Nadu"),

    # Telangana
    ("Hyderabad", "Telangana"),
    ("Warangal", "Telangana"),
    ("Nizamabad", "Telangana"),
    ("Khammam", "Telangana"),
    ("Karimnagar", "Telangana"),
    ("Ramagundam", "Telangana"),
    ("Mahabubnagar", "Telangana"),
    ("Nalgonda", "Telangana"),
    ("Adilabad", "Telangana"),
    ("Suryapet", "Telangana"),
    ("Miryalaguda", "Telangana"),
    ("Siddipet", "Telangana"),
    ("Jagtial", "Telangana"),
    ("Mancherial", "Telangana"),
    ("Secunderabad", "Telangana"),
    ("Patancheru", "Telangana"),

    # Tripura
    ("Agartala", "Tripura"),
    ("Udaipur (Tripura)", "Tripura"),
    ("Dharmanagar", "Tripura"),
    ("Kailashahar", "Tripura"),

    # Uttar Pradesh
    ("Lucknow", "Uttar Pradesh"),
    ("Kanpur", "Uttar Pradesh"),
    ("Ghaziabad", "Uttar Pradesh"),
    ("Agra", "Uttar Pradesh"),
    ("Meerut", "Uttar Pradesh"),
    ("Varanasi", "Uttar Pradesh"),
    ("Prayagraj", "Uttar Pradesh"),
    ("Bareilly", "Uttar Pradesh"),
    ("Aligarh", "Uttar Pradesh"),
    ("Moradabad", "Uttar Pradesh"),
    ("Saharanpur", "Uttar Pradesh"),
    ("Gorakhpur", "Uttar Pradesh"),
    ("Noida", "Uttar Pradesh"),
    ("Greater Noida", "Uttar Pradesh"),
    ("Firozabad", "Uttar Pradesh"),
    ("Jhansi", "Uttar Pradesh"),
    ("Muzaffarnagar", "Uttar Pradesh"),
    ("Mathura", "Uttar Pradesh"),
    ("Shahjahanpur", "Uttar Pradesh"),
    ("Rampur", "Uttar Pradesh"),
    ("Mau", "Uttar Pradesh"),
    ("Farrukhabad", "Uttar Pradesh"),
    ("Hapur", "Uttar Pradesh"),
    ("Etawah", "Uttar Pradesh"),
    ("Mirzapur", "Uttar Pradesh"),
    ("Bulandshahr", "Uttar Pradesh"),
    ("Sambhal", "Uttar Pradesh"),
    ("Amroha", "Uttar Pradesh"),
    ("Hardoi", "Uttar Pradesh"),
    ("Fatehpur", "Uttar Pradesh"),
    ("Raebareli", "Uttar Pradesh"),
    ("Orai", "Uttar Pradesh"),
    ("Sitapur", "Uttar Pradesh"),
    ("Bahraich", "Uttar Pradesh"),
    ("Modinagar", "Uttar Pradesh"),
    ("Unnao", "Uttar Pradesh"),
    ("Jaunpur", "Uttar Pradesh"),
    ("Lakhimpur", "Uttar Pradesh"),
    ("Hathras", "Uttar Pradesh"),
    ("Banda", "Uttar Pradesh"),
    ("Pilibhit", "Uttar Pradesh"),
    ("Barabanki", "Uttar Pradesh"),
    ("Khurja", "Uttar Pradesh"),
    ("Gonda", "Uttar Pradesh"),
    ("Mainpuri", "Uttar Pradesh"),
    ("Lalitpur", "Uttar Pradesh"),
    ("Etah", "Uttar Pradesh"),
    ("Deoria", "Uttar Pradesh"),
    ("Basti", "Uttar Pradesh"),
    ("Ayodhya", "Uttar Pradesh"),
    ("Sultanpur", "Uttar Pradesh"),
    ("Azamgarh", "Uttar Pradesh"),
    ("Bijnor", "Uttar Pradesh"),
    ("Ballia", "Uttar Pradesh"),
    ("Dadri", "Uttar Pradesh"),

    # Uttarakhand
    ("Dehradun", "Uttarakhand"),
    ("Haridwar", "Uttarakhand"),
    ("Roorkee", "Uttarakhand"),
    ("Haldwani", "Uttarakhand"),
    ("Rudrapur", "Uttarakhand"),
    ("Kashipur", "Uttarakhand"),
    ("Rishikesh", "Uttarakhand"),
    ("Nainital", "Uttarakhand"),
    ("Kotdwar", "Uttarakhand"),
    ("Pithoragarh", "Uttarakhand"),
    ("Almora", "Uttarakhand"),
    ("Selaqui", "Uttarakhand"),
    ("Pantnagar", "Uttarakhand"),

    # West Bengal
    ("Kolkata", "West Bengal"),
    ("Howrah", "West Bengal"),
    ("Asansol", "West Bengal"),
    ("Siliguri", "West Bengal"),
    ("Durgapur", "West Bengal"),
    ("Bardhaman", "West Bengal"),
    ("Malda", "West Bengal"),
    ("Baharampur", "West Bengal"),
    ("Habra", "West Bengal"),
    ("Kharagpur", "West Bengal"),
    ("Shantipur", "West Bengal"),
    ("Dankuni", "West Bengal"),
    ("Haldia", "West Bengal"),
    ("Raiganj", "West Bengal"),
    ("Krishnanagar", "West Bengal"),
    ("Nabadwip", "West Bengal"),
    ("Medinipur", "West Bengal"),
    ("Jalpaiguri", "West Bengal"),
    ("Balurghat", "West Bengal"),
    ("Basirhat", "West Bengal"),
    ("Bankura", "West Bengal"),
    ("Chakdaha", "West Bengal"),
    ("Darjeeling", "West Bengal"),
    ("Alipurduar", "West Bengal"),
    ("Purulia", "West Bengal"),
    ("Kalyani", "West Bengal"),
    ("Rajarhat", "West Bengal"),
    ("Barasat", "West Bengal"),

    # Union Territories
    ("New Delhi", "Delhi"),
    ("Delhi", "Delhi"),
    ("Dwarka (Delhi)", "Delhi"),
    ("Rohini", "Delhi"),
    ("Okhla", "Delhi"),
    ("Chandigarh", "Chandigarh"),
    ("Srinagar", "Jammu and Kashmir"),
    ("Jammu", "Jammu and Kashmir"),
    ("Anantnag", "Jammu and Kashmir"),
    ("Baramulla", "Jammu and Kashmir"),
    ("Udhampur", "Jammu and Kashmir"),
    ("Kathua", "Jammu and Kashmir"),
    ("Leh", "Ladakh"),
    ("Kargil", "Ladakh"),
    ("Puducherry", "Puducherry"),
    ("Karaikal", "Puducherry"),
    ("Yanam", "Puducherry"),
    ("Mahe", "Puducherry"),
    ("Port Blair", "Andaman and Nicobar Islands"),
    ("Silvassa", "Dadra and Nagar Haveli and Daman and Diu"),
    ("Daman", "Dadra and Nagar Haveli and Daman and Diu"),
    ("Diu", "Dadra and Nagar Haveli and Daman and Diu"),
    ("Kavaratti", "Lakshadweep"),
]

# Deduplicate cleanly at import time preserving first canonical spelling
_SEEN: Dict[str, Tuple[str, str]] = {}
for _city_name, _state_name in _RAW_INDIA_CITIES:
    _clean_city = re.sub(r"\s+", " ", _city_name.strip())
    _key = _clean_city.lower()
    if _key and _key not in _SEEN:
        _SEEN[_key] = (_clean_city, _state_name.strip())

# Common well-known city aliases -> canonical display name (still searchable!)
_CITY_ALIASES: Dict[str, str] = {
    "bangalore": "Bengaluru",
    "gurgaon": "Gurugram",
    "baroda": "Vadodara",
    "calcutta": "Kolkata",
    "bombay": "Mumbai",
    "madras": "Chennai",
    "allahabad": "Prayagraj",
    "faizabad": "Ayodhya",
    "poona": "Pune",
    "trivandrum": "Thiruvananthapuram",
    "cochin": "Kochi",
    "calicut": "Kozhikode",
    "mysore": "Mysuru",
    "mangalore": "Mangaluru",
    "belgaum": "Belagavi",
    "hubli": "Hubballi",
    "pondicherry": "Puducherry",
    "vizag": "Visakhapatnam",
    "ahmadabad": "Ahmedabad",
    "amdavad": "Ahmedabad",
}

INDIA_CITIES: List[Tuple[str, str]] = sorted(_SEEN.values(), key=lambda x: x[0].lower())
CITY_CANONICAL_MAP: Dict[str, Tuple[str, str]] = _SEEN


def _smart_title_case(text: str) -> str:
    """Format custom city names cleanly into Title Case (preventing 'vapi' vs 'Vapi' duplicates)."""
    parts = re.split(r"(\s+|\-)", text)
    out = []
    for p in parts:
        if not p or p.isspace() or p == "-":
            out.append(p)
        elif p.lower() in ("da", "de", "and", "of", "the"):
            out.append(p.lower())
        else:
            out.append(p[0].upper() + p[1:].lower())
    return "".join(out)


def canonicalize_city_name(
    raw_city: Optional[str],
    existing_cities: Optional[List[str]] = None,
) -> Optional[str]:
    """
    Trim, collapse spaces, and resolve to a single canonical Title-Case spelling so
    variants like 'ahmedabad', 'AHMEDABAD', 'Ahmedabad' never create duplicate entries.
    """
    cleaned = re.sub(r"\s+", " ", (raw_city or "").strip())
    if not cleaned:
        return None
    low = cleaned.lower()

    # Exact canonical Indian city match
    if low in CITY_CANONICAL_MAP:
        return CITY_CANONICAL_MAP[low][0]

    # Legacy/alternate spelling match (e.g. bangalore -> Bengaluru, baroda -> Vadodara)
    if low in _CITY_ALIASES:
        return _CITY_ALIASES[low]

    # Reuse existing org custom city casing if already formatted properly
    if existing_cities:
        for ec in existing_cities:
            ec_clean = re.sub(r"\s+", " ", (ec or "").strip())
            if ec_clean.lower() == low:
                return _smart_title_case(ec_clean) if ec_clean.islower() or ec_clean.isupper() else ec_clean

    return _smart_title_case(cleaned)


def deduplicate_city_list(raw_cities: List[Optional[str]]) -> List[str]:
    """Return sorted list of unique cities deduplicated strictly case-insensitively."""
    dedup: Dict[str, str] = {}
    for raw in raw_cities or []:
        canon = canonicalize_city_name(raw)
        if not canon:
            continue
        k = canon.lower()
        if k not in dedup:
            dedup[k] = canon
    return sorted(dedup.values(), key=lambda c: c.lower())


def search_india_cities(
    q: Optional[str] = None,
    extra_cities: Optional[List[str]] = None,
    limit: int = 25,
) -> List[Dict[str, str]]:
    """
    Search Indian cities + custom org cities with ranked autosuggestion matching
    and strict case-insensitive deduplication.
    """
    limit = max(1, min(int(limit or 25), 100))
    clean_q = re.sub(r"\s+", " ", (q or "").strip()).lower()

    # Build merged deduplicated catalog keyed by lower(city)
    merged: Dict[str, Dict[str, object]] = {}
    org_keys = set()

    for rc in extra_cities or []:
        canon = canonicalize_city_name(rc)
        if not canon:
            continue
        k = canon.lower()
        org_keys.add(k)
        state = CITY_CANONICAL_MAP[k][1] if k in CITY_CANONICAL_MAP else "Custom"
        merged[k] = {
            "city": canon,
            "state": state,
            "label": f"{canon}, {state}" if state and state != "Custom" else canon,
            "in_org": True,
        }

    for cname, sname in INDIA_CITIES:
        k = cname.lower()
        if k not in merged:
            merged[k] = {
                "city": cname,
                "state": sname,
                "label": f"{cname}, {sname}",
                "in_org": False,
            }

    if not clean_q:
        # Show existing org cities first, then major metros/top cities
        popular = [
            "Ahmedabad", "Surat", "Vadodara", "Rajkot", "Mumbai", "Pune", "Thane",
            "New Delhi", "Gurugram", "Noida", "Bengaluru", "Hyderabad", "Chennai",
            "Kolkata", "Jaipur", "Indore", "Bhopal", "Lucknow", "Chandigarh", "Kochi",
        ]
        ordered: List[Dict[str, object]] = []
        seen_out = set()
        for ok in sorted(org_keys):
            item = merged[ok]
            ordered.append(item)
            seen_out.add(ok)
        for p in popular:
            pk = p.lower()
            if pk in merged and pk not in seen_out:
                ordered.append(merged[pk])
                seen_out.add(pk)
        if len(ordered) < limit:
            for item in merged.values():
                ck = str(item["city"]).lower()
                if ck not in seen_out:
                    ordered.append(item)
                    seen_out.add(ck)
                if len(ordered) >= limit:
                    break
        return ordered[:limit]

    # Alias hint support (e.g., typing 'baroda' matches 'Vadodara')
    alias_target = None
    for ak, av in _CITY_ALIASES.items():
        if ak.startswith(clean_q):
            alias_target = av.lower()
            break

    tier_org_prefix = []
    tier_prefix = []
    tier_alias = []
    tier_substring = []
    tier_state = []

    for ck, item in merged.items():
        cname_low = str(item["city"]).lower()
        state_low = str(item["state"]).lower()
        if cname_low.startswith(clean_q):
            if item["in_org"]:
                tier_org_prefix.append(item)
            else:
                tier_prefix.append(item)
        elif alias_target and ck == alias_target:
            tier_alias.append(item)
        elif clean_q in cname_low:
            tier_substring.append(item)
        elif clean_q in state_low:
            tier_state.append(item)

    for bucket in (tier_org_prefix, tier_prefix, tier_alias, tier_substring, tier_state):
        bucket.sort(key=lambda x: str(x["city"]).lower())

    combined = tier_org_prefix + tier_prefix + tier_alias + tier_substring + tier_state
    return combined[:limit]
