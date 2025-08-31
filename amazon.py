import time
from bs4 import BeautifulSoup
import pandas as pd
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
import unicodedata
from flask import Flask, render_template, request, jsonify, send_file
import os
from datetime import datetime
import threading
import queue

app = Flask(__name__)

# Global variables for managing scraping sessions
scraping_queue = queue.Queue()
scraping_results = {}
scraping_status = {}

def get_browser():
    service = Service(ChromeDriverManager().install())
    browser = webdriver.Chrome(service=service) 
    return browser

def clean_text(text):
    text = unicodedata.normalize("NFKD", text)
    return text.replace('\u200e', '').strip()

def get_title(soup):
    try:
        title = soup.find("span", attrs={"id": 'productTitle'}).text.strip()
        title = clean_text(title)
    except AttributeError:
        title = ""
    return title

def get_price(soup):
    try:
        price = soup.find("span", attrs={'class': 'a-price-whole'}).text.strip()
        price_fraction = soup.find("span", attrs={'class': 'a-price-fraction'}).text.strip()
        price = price + price_fraction
        price = clean_text(price)
    except AttributeError:
        price = ""
    return price

def get_rating(soup):
    try:
        rating = soup.find("span", attrs={'class': 'a-icon-alt'}).text.split(' ')[0].strip()
        rating = clean_text(rating)
    except AttributeError:
        rating = ""
    return rating

def get_brand(soup):
    try:
        brand = ""
        for th in soup.find_all("th"):
            if "Brand" in th.text:
                brand = th.find_next("td").text.strip()
                brand = clean_text(brand)
                break
    except AttributeError:
        brand = "Brand data not available"
    return brand

def get_category(soup):
    try:
        category = soup.find("a", attrs={'class': 'a-link-normal a-color-tertiary'}).text.strip()
        category = clean_text(category)
    except AttributeError:
        category = ""
    return category

def get_sales_rank(soup):
    try:
        rank = ""
        for th in soup.find_all("th"):
            if "Best Sellers Rank" in th.text:
                rank = th.find_next("td").text.strip()
                rank = clean_text(rank)
                break
    except AttributeError:
        rank = "Sales rank data not available"
    return rank

def get_images(soup):
    try:
        images = [img['src'] for img in soup.find_all('img', class_='a-dynamic-image')]
    except AttributeError:
        images = []
    return images

def scrape_data_from_url(url, browser):
    try:
        browser.get(url)
        time.sleep(3)
        soup = BeautifulSoup(browser.page_source, "html.parser")

        title = get_title(soup)
        price = get_price(soup)
        rating = get_rating(soup)
        brand = get_brand(soup)
        category = get_category(soup)
        sales_rank = get_sales_rank(soup)
        images = get_images(soup)

        data = {
            'Title': title,
            'Price': price,
            'Rating': rating,
            'Brand': brand,
            'Category': category,
            'Sales Rank': sales_rank,
            'Images': images,
            'URL': url
        }
        return data
    except Exception as e:
        print("Error:", e)
        return None

def search_and_scrape_amazon(query, session_id):
    browser = None
    try:
        scraping_status[session_id] = "Starting browser..."
        browser = get_browser()
        
        scraping_status[session_id] = "Searching for products..."
        browser.get("https://www.amazon.com")
        search_box = WebDriverWait(browser, 10).until(EC.visibility_of_element_located((By.ID, "twotabsearchtextbox")))
        search_box.send_keys(query)
        search_box.send_keys(Keys.RETURN)
        time.sleep(5)

        scraping_status[session_id] = "Collecting product URLs..."
        urls = set()
        results = browser.find_elements(By.CSS_SELECTOR, "a.a-link-normal.a-text-normal")
        for result in results:
            url = result.get_attribute("href")
            if url and url.startswith("https://www.amazon.com"):
                urls.add(url)

        scraped_data = []
        total_urls = len(urls)
        for i, url in enumerate(urls, 1):
            scraping_status[session_id] = f"Scraping product {i}/{total_urls}..."
            data = scrape_data_from_url(url, browser)
            if data:
                scraped_data.append(data)

        # Save to CSV
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f'amazon_{query.replace(" ", "_")}_{timestamp}.csv'
        df = pd.DataFrame(scraped_data)
        df.to_csv(filename, index=False)
        
        scraping_results[session_id] = {
            'data': scraped_data,
            'filename': filename,
            'total_products': len(scraped_data)
        }
        scraping_status[session_id] = "Completed"
        
    except Exception as e:
        scraping_status[session_id] = f"Error: {str(e)}"
        print("Error:", e)
    finally:
        if browser:
            browser.quit()

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/scrape', methods=['POST'])
def start_scrape():
    query = request.form.get('query', '').strip()
    if not query:
        return jsonify({'error': 'Please enter a search query'}), 400
    
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    scraping_status[session_id] = "Initializing..."
    
    # Start scraping in a separate thread
    thread = threading.Thread(target=search_and_scrape_amazon, args=(query, session_id))
    thread.daemon = True
    thread.start()
    
    return jsonify({'session_id': session_id, 'message': 'Scraping started'})

@app.route('/status/<session_id>')
def get_status(session_id):
    status = scraping_status.get(session_id, 'Session not found')
    return jsonify({'status': status})

@app.route('/results/<session_id>')
def get_results(session_id):
    if session_id in scraping_results:
        return jsonify(scraping_results[session_id])
    return jsonify({'error': 'Results not found'}), 404

@app.route('/download/<session_id>')
def download_csv(session_id):
    if session_id in scraping_results:
        filename = scraping_results[session_id]['filename']
        if os.path.exists(filename):
            return send_file(filename, as_attachment=True, download_name=filename)
    return jsonify({'error': 'File not found'}), 404

if __name__ == "__main__":
    # Create templates directory if it doesn't exist
    os.makedirs('templates', exist_ok=True)
    app.run(debug=True, host='0.0.0.0', port=5000)
