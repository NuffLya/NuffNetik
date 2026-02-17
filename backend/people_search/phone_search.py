
import asyncio
import re
from typing import Dict, List, Optional
from utils.logger import api_logger
import httpx
from bs4 import BeautifulSoup
from web_search.advanced_search import get_with_retry, get_base_headers


async def check_hlr_validity(phone: str) -> Dict:
    result = {
        "valid": False,
        "type": None,  # 'физический' или 'виртуал'
        "mcc": None,
        "mnc": None,
        "imsi": None,
        "msc": None
    }
    
    try:
        url = f"https://smsc.ru/testhlr?number={phone}"
        api_logger.info(f"PHONE SEARCH | [HLR] Проверка валидности: {url}")
        
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response:
            url = f"https://phonenum.info/phone/{phone}"
            response = await get_with_retry(url, max_retries=2, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.warning(f"PHONE SEARCH | [HLR] Ошибка получения данных для {phone}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        text = soup.get_text().lower()
        
        try:
            mcc_elem = soup.find(string=re.compile(r'MCC:'))
            if mcc_elem:
                result["mcc"] = mcc_elem.find_next().get_text(strip=True) if mcc_elem.find_next() else None
            
            mnc_elem = soup.find(string=re.compile(r'MNC:'))
            if mnc_elem:
                result["mnc"] = mnc_elem.find_next().get_text(strip=True) if mnc_elem.find_next() else None
            
            imsi_elem = soup.find(string=re.compile(r'IMSI:'))
            if imsi_elem:
                result["imsi"] = imsi_elem.find_next().get_text(strip=True) if imsi_elem.find_next() else None
            
            msc_elem = soup.find(string=re.compile(r'MSC:'))
            if msc_elem:
                result["msc"] = msc_elem.find_next().get_text(strip=True) if msc_elem.find_next() else None
        except Exception as e:
            api_logger.debug(f"PHONE SEARCH | [HLR] Ошибка парсинга полей: {str(e)[:50]}")
        
        if 'красный' in text:
            result["type"] = "физический"
            result["valid"] = True
        elif result["msc"] and result["mcc"]:
            if result["mcc"] == "250" and result["mnc"] and 'msc' not in text:
                result["type"] = "физический"
                result["valid"] = True
            else:
                result["type"] = "виртуал или физ"
                result["valid"] = True
        else:
            result["type"] = "неизвестно"
        
        api_logger.info(f"PHONE SEARCH | [HLR] {phone}: тип={result['type']}, валид={result['valid']}")
        
    except Exception as e:
        api_logger.warning(f"PHONE SEARCH | [HLR] Ошибка для {phone}: {str(e)[:100]}")
    
    return result


async def search_getcontact(phone: str) -> Dict:
    result = {
        "tags": [],
        "relatives": [],
        "fio": None
    }
    
    try:
        url = f"https://getcontact.com/search?phone={phone}"
        api_logger.info(f"PHONE SEARCH | [GetContact] Поиск: {url}")
        
        headers = get_base_headers()
        headers['Accept-Language'] = 'ru-RU'
        
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.debug(f"PHONE SEARCH | [GetContact] Ошибка для {phone}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        tag_divs = soup.find_all('div', class_=re.compile(r'tag'))
        if not tag_divs:
            tag_divs = soup.find_all('div', attrs={'class': lambda x: x and 'tag' in x.lower()})
        
        tags = []
        for tag_div in tag_divs:
            tag_text = tag_div.get_text(strip=True)
            if tag_text and len(tag_text) > 1:
                tags.append(tag_text)
        
        spam_keywords = ['такси', 'доставка', 'реклама', 'spam']
        filtered_tags = []
        tag_counts = {}
        
        for tag in tags:
            tag_lower = tag.lower()
            if any(spam in tag_lower for spam in spam_keywords):
                continue
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
            if tag_counts[tag] > 2:
                filtered_tags.append(tag)
        
        result["tags"] = list(set(filtered_tags))
        
        relative_keywords = ['мама', 'папа', 'брат', 'сестра', 'жена', 'муж', 'родител', 'семья']
        relatives = []
        for tag in tags:
            tag_lower = tag.lower()
            if any(keyword in tag_lower for keyword in relative_keywords):
                relatives.append(tag)
        
        result["relatives"] = list(set(relatives))
        
        fio_candidates = []
        for tag in filtered_tags:
            words = tag.split()
            if len(words) >= 2 and len(words) <= 3:
                if all(word[0].isupper() if word else False for word in words):
                    fio_candidates.append(tag)
        
        if fio_candidates:
            result["fio"] = fio_candidates[0]
        
        api_logger.info(f"PHONE SEARCH | [GetContact] {phone}: найдено {len(result['tags'])} тегов, {len(result['relatives'])} родственников")
        
    except Exception as e:
        api_logger.warning(f"PHONE SEARCH | [GetContact] Ошибка для {phone}: {str(e)[:100]}")
    
    return result


async def search_truecaller(phone: str) -> Dict:
    result = {
        "name": None,
        "region": None,
        "valid": False
    }
    
    try:
        url = f"https://www.truecaller.com/search/ru/{phone}"
        api_logger.info(f"PHONE SEARCH | [TrueCaller] Поиск: {url}")
        
        headers = get_base_headers()
        headers['Accept-Language'] = 'ru-RU'
        
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.debug(f"PHONE SEARCH | [TrueCaller] Ошибка для {phone}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        script_tags = soup.find_all('script', type='application/ld+json')
        for script in script_tags:
            try:
                import json
                data = json.loads(script.string)
                if isinstance(data, dict):
                    if 'name' in data:
                        result["name"] = data['name']
                    if 'address' in data and isinstance(data['address'], dict):
                        if 'addressRegion' in data['address']:
                            result["region"] = data['address']['addressRegion']
            except:
                continue
        
        if not result["name"]:
            name_elem = soup.find('h1') or soup.find('div', class_=re.compile(r'name'))
            if name_elem:
                result["name"] = name_elem.get_text(strip=True)
        
        result["valid"] = result["name"] is not None
        
        api_logger.info(f"PHONE SEARCH | [TrueCaller] {phone}: имя={result['name']}, регион={result['region']}")
        
    except Exception as e:
        api_logger.warning(f"PHONE SEARCH | [TrueCaller] Ошибка для {phone}: {str(e)[:100]}")
    
    return result


async def check_messengers(phone: str) -> Dict:
    result = {
        "whatsapp": {},
        "viber": {},
        "telegram": []
    }
    
    try:
        try:
            url = f"https://wa.me/{phone.replace('+', '')}"
            api_logger.info(f"PHONE SEARCH | [Messengers] WhatsApp: {url}")
            
            response = await get_with_retry(url, max_retries=2, delay=1.0)
            if response and response.status_code == 200:
                soup = BeautifulSoup(response.text, 'html.parser')
                og_title = soup.find('meta', property='og:title')
                if og_title:
                    result["whatsapp"]["name"] = og_title.get('content', '')
                
                bio_elem = soup.find('div', class_=re.compile(r'bio|description'))
                if bio_elem:
                    result["whatsapp"]["bio"] = bio_elem.get_text(strip=True)
                    
                    email_match = re.search(r'\b[\w\.-]+@[\w\.-]+\.\w+\b', result["whatsapp"]["bio"])
                    if email_match:
                        result["whatsapp"]["email"] = email_match.group()
        except Exception as e:
            api_logger.debug(f"PHONE SEARCH | [Messengers] WhatsApp ошибка: {str(e)[:50]}")
        
        try:
            url = f"https://botapi.co/viber/{phone}"
            api_logger.info(f"PHONE SEARCH | [Messengers] Viber: {url}")
            
            response = await get_with_retry(url, max_retries=2, delay=1.0)
            if response and response.status_code == 200:
                soup = BeautifulSoup(response.text, 'html.parser')
                status_elem = soup.find('div', class_=re.compile(r'status'))
                name_elem = soup.find('div', class_=re.compile(r'name'))
                if status_elem:
                    result["viber"]["status"] = status_elem.get_text(strip=True)
                if name_elem:
                    result["viber"]["name"] = name_elem.get_text(strip=True)
        except Exception as e:
            api_logger.debug(f"PHONE SEARCH | [Messengers] Viber ошибка: {str(e)[:50]}")
        
        api_logger.info(f"PHONE SEARCH | [Messengers] {phone}: WhatsApp={bool(result['whatsapp'])}, Viber={bool(result['viber'])}")
        
    except Exception as e:
        api_logger.warning(f"PHONE SEARCH | [Messengers] Ошибка для {phone}: {str(e)[:100]}")
    
    return result


async def search_social_ads(phone: str) -> List[Dict]:
    results = []
    
    try:
        from web_search import duckduckgo_search, yandex_search
        
        dork = f'intext:"{phone}" site:vk.com OR site:ok.ru OR site:avito.ru OR site:yula.ru'
        api_logger.info(f"PHONE SEARCH | [Social/Ads] Dork: {dork}")
        
        search_results = await duckduckgo_search(dork, max_results=20, target_type="phone")
        if not search_results:
            search_results = await yandex_search(dork, max_results=20, target_type="phone")
        
        for item in search_results:
            snippet = item.get("snippet", "")
            url = item.get("url", "")
            
            fio_match = re.search(r'\b[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\b', snippet)
            address_match = re.search(r'\b[А-ЯЁ][а-яё]+(?:ская|ский|ская)\s+(?:улица|ул\.|проспект|пр\.)', snippet, re.I)
            
            results.append({
                "url": url,
                "title": item.get("title", ""),
                "snippet": snippet,
                "fio": fio_match.group() if fio_match else None,
                "address": address_match.group() if address_match else None,
                "source": item.get("domain", "")
            })
        
        api_logger.info(f"PHONE SEARCH | [Social/Ads] {phone}: найдено {len(results)} результатов")
        
    except Exception as e:
        api_logger.warning(f"PHONE SEARCH | [Social/Ads] Ошибка для {phone}: {str(e)[:100]}")
    
    return results


async def search_leaks(phone: str) -> List[Dict]:
    results = []
    
    try:
        try:
            url = f"https://reveng.ee/search?phone={phone}"
            response = await get_with_retry(url, max_retries=2, delay=2.0)
            if response and response.status_code == 200:
                soup = BeautifulSoup(response.text, 'html.parser')
                leak_items = soup.find_all('div', class_=re.compile(r'leak|result'))
                for item in leak_items:
                    text = item.get_text(strip=True)
                    if 'leak' in text.lower():
                        results.append({
                            "source": "reveng.ee",
                            "data": text[:200],
                            "url": url
                        })
        except Exception as e:
            api_logger.debug(f"PHONE SEARCH | [Leaks] reveng.ee ошибка: {str(e)[:50]}")
        
        from web_search import duckduckgo_search
        
        dork = f'"{phone}" site:ghostproject.fr OR site:hacked-emails.com OR site:weleakinfo.com OR site:leakedsource.ru'
        search_results = await duckduckgo_search(dork, max_results=10, target_type="phone")
        
        for item in search_results:
            results.append({
                "source": item.get("domain", ""),
                "url": item.get("url", ""),
                "snippet": item.get("snippet", ""),
                "title": item.get("title", "")
            })
        
        api_logger.info(f"PHONE SEARCH | [Leaks] {phone}: найдено {len(results)} утечек")
        
    except Exception as e:
        api_logger.warning(f"PHONE SEARCH | [Leaks] Ошибка для {phone}: {str(e)[:100]}")
    
    return results


async def phone_search_full_cycle(phone: str) -> Dict:
    result = {
        "phone": phone,
        "hlr_check": {},
        "getcontact": {},
        "truecaller": {},
        "messengers": {},
        "social_ads": [],
        "leaks": [],
        "validated": {},
        "fio": None,
        "address": None,
        "relatives": []
    }
    
    api_logger.info(f"PHONE SEARCH | [Full Cycle] Начало для {phone}")
    
    try:
        hlr_result = await check_hlr_validity(phone)
        result["hlr_check"] = hlr_result
        
        if hlr_result.get("type") == "виртуал":
            api_logger.info(f"PHONE SEARCH | [Full Cycle] {phone}: виртуальный номер, пропускаем")
            return result
        
        getcontact_result = await search_getcontact(phone)
        result["getcontact"] = getcontact_result
        if getcontact_result.get("fio"):
            result["fio"] = getcontact_result["fio"]
        if getcontact_result.get("relatives"):
            result["relatives"].extend(getcontact_result["relatives"])
        
        truecaller_result = await search_truecaller(phone)
        result["truecaller"] = truecaller_result
        if truecaller_result.get("name") and not result["fio"]:
            result["fio"] = truecaller_result["name"]
        
        messengers_result = await check_messengers(phone)
        result["messengers"] = messengers_result
        
        social_ads_result = await search_social_ads(phone)
        result["social_ads"] = social_ads_result
        
        leaks_result = await search_leaks(phone)
        result["leaks"] = leaks_result
        
        fios = []
        addresses = []
        
        if result["fio"]:
            fios.append(result["fio"])
        for item in social_ads_result:
            if item.get("fio"):
                fios.append(item["fio"])
            if item.get("address"):
                addresses.append(item["address"])
        
        from advanced_search import validate_multisource
        if fios:
            is_valid, confidence = validate_multisource(fios, min_sources=2)
            result["validated"]["fio"] = {
                "valid": is_valid,
                "confidence": confidence,
                "value": max(set(fios), key=fios.count) if fios else None
            }
            if is_valid and result["validated"]["fio"]["value"]:
                result["fio"] = result["validated"]["fio"]["value"]
        
        if addresses:
            is_valid, confidence = validate_multisource(addresses, min_sources=3)
            result["validated"]["address"] = {
                "valid": is_valid,
                "confidence": confidence,
                "value": max(set(addresses), key=addresses.count) if addresses else None
            }
            if is_valid and result["validated"]["address"]["value"]:
                result["address"] = result["validated"]["address"]["value"]
        
        api_logger.info(f"PHONE SEARCH | [Full Cycle] {phone}: завершено, ФИО={result['fio']}, адрес={result['address']}")
        
    except Exception as e:
        api_logger.error(f"PHONE SEARCH | [Full Cycle] Ошибка для {phone}: {str(e)[:200]}", exc_info=True)
        result["error"] = str(e)[:200]
    
    return result
