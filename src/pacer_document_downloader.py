"""
PACER Document Downloader Module

This module provides functionality to download PDF documents from PACER case links.
Login is performed once and the session is maintained for multiple downloads.
"""

import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple
from urllib.parse import urljoin

import requests
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoSuchElementException, TimeoutException

from . import gcs_uploader

logger = logging.getLogger(__name__)


@dataclass
class DownloadResult:
    """Result of a document download operation."""
    
    success: bool
    case_url: str
    file_path: Optional[str] = None
    error_message: Optional[str] = None
    page_count: Optional[int] = None
    skipped_reason: Optional[str] = None
    cost: Optional[float] = None
    gcs_path: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert result to dictionary."""
        return {
            "success": self.success,
            "case_url": self.case_url,
            "file_path": self.file_path,
            "error_message": self.error_message,
            "page_count": self.page_count,
            "skipped_reason": self.skipped_reason,
            "cost": self.cost,
            "gcs_path": self.gcs_path,
        }


class PacerDocumentDownloader:
    """
    Downloads PDF documents from PACER case links.
    
    Login is performed once during initialization and the session is maintained
    for all subsequent downloads.
    """
    
    LOGIN_URL = "https://pacer.login.uscourts.gov/csologin/login.jsf"
    MAX_COST_THRESHOLD = 3.00  # Maximum cost in USD to proceed with download
    
    def __init__(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        output_dir: Optional[str] = None,
        headless: bool = False,
        wait_timeout: int = 30,
        upload_to_gcs: bool = False,
        gcs_bucket_name: Optional[str] = None,
    ):
        """
        Initialize the PACER document downloader.
        
        Args:
            username: PACER username (defaults to PACER_USER or PACER_USERNAME env var)
            password: PACER password (defaults to PACER_PASS or PACER_PASSWORD env var)
            output_dir: Directory to save downloaded PDFs (defaults to ./downloads)
            headless: Run browser in headless mode
            wait_timeout: Timeout for WebDriverWait in seconds
            upload_to_gcs: Whether to upload downloaded PDFs to GCS
            gcs_bucket_name: GCS bucket name for uploads (defaults to GCS_BUCKET env var)
        """
        # Resolve credentials from environment if not provided
        self.username = username or os.getenv("PACER_USER") or os.getenv("PACER_USERNAME")
        self.password = password or os.getenv("PACER_PASS") or os.getenv("PACER_PASSWORD")
        
        if not self.username or not self.password:
            raise ValueError(
                "PACER credentials are required. Provide username/password or set "
                "PACER_USER/PACER_PASS (or PACER_USERNAME/PACER_PASSWORD) environment variables."
            )
        
        # Setup output directory
        self.output_dir = Path(output_dir) if output_dir else Path("./downloads")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        self.wait_timeout = wait_timeout
        self.headless = headless
        
        # GCS upload configuration
        self.upload_to_gcs = upload_to_gcs
        self.gcs_bucket_name = gcs_bucket_name or os.getenv("GCS_BUCKET")
        if self.upload_to_gcs and not self.gcs_bucket_name:
            logger.warning(
                "GCS upload enabled but no bucket name provided. "
                "Set gcs_bucket_name parameter or GCS_BUCKET environment variable."
            )
        
        # Initialize browser and perform login
        logger.info("Initializing browser and logging into PACER...")
        self.driver = None
        self.session = None
        self._initialize_browser()
        self._login()
        logger.info("Login successful. Ready to download documents.")
    
    def _initialize_browser(self):
        """Initialize the Selenium WebDriver."""
        options = webdriver.ChromeOptions()
        if self.headless:
            options.add_argument("--headless")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-blink-features=AutomationControlled")
        
        self.driver = webdriver.Chrome(options=options)
        self.driver.maximize_window()
        self.wait = WebDriverWait(self.driver, self.wait_timeout)
        
        # Initialize requests session for PDF downloads
        self.session = requests.Session()
    
    def _login(self):
        """Perform login to PACER and capture cookies."""
        try:
            logger.info(f"Navigating to login page: {self.LOGIN_URL}")
            self.driver.get(self.LOGIN_URL)
            
            # Wait for login form and fill credentials
            username_field = self.wait.until(
                EC.presence_of_element_located((By.ID, "loginForm:loginName"))
            )
            username_field.send_keys(self.username)
            
            password_field = self.driver.find_element(By.ID, "loginForm:password")
            password_field.send_keys(self.password)
            
            # Click login button
            login_button = self.driver.find_element(By.ID, "loginForm:fbtnLogin")
            login_button.click()
            
            # Wait for login to complete (may need to accept redaction policy)
            time.sleep(5)
            
            # Capture cookies for requests session
            selenium_cookies = self.driver.get_cookies()
            for cookie in selenium_cookies:
                self.session.cookies.set(cookie['name'], cookie['value'])
            
            logger.info(f"Login successful. Captured {len(selenium_cookies)} cookies.")
            
        except Exception as e:
            logger.error(f"Login failed: {e}")
            raise
    
    def download_document(
        self,
        case_url: str,
        document_number: int = 1,
        output_filename: Optional[str] = None,
    ) -> DownloadResult:
        """
        Download a PDF document from a PACER case link.
        
        Args:
            case_url: URL to the PACER case docket report
            document_number: Document number to download (default: 1)
            output_filename: Optional custom filename for the PDF
            
        Returns:
            DownloadResult with success status and details
        """
        logger.info(f"Processing case URL: {case_url} (document #{document_number})")
        
        try:
            # Navigate to case URL
            logger.info(f"Navigating to case URL: {case_url}")
            self.driver.get(case_url)
            
            # Set document number range (from document_number to document_number)
            try:
                from_input = self.driver.find_element(By.NAME, "documents_numbered_from_")
                from_input.clear()
                from_input.send_keys(str(document_number))
                
                to_input = self.driver.find_element(By.NAME, "documents_numbered_to_")
                to_input.clear()
                to_input.send_keys(str(document_number))
                
                # Click "Run Report" button
                run_button = self.driver.find_element(By.NAME, "button1")
                run_button.click()
                logger.info(f"Submitted document range: {document_number} to {document_number}")
            except NoSuchElementException:
                logger.warning("Could not find document number input fields. Proceeding...")
            
            # Process docket report - check for complaint in first row
            complaint_clicked = self._process_docket_report_row()

            # Wait untill page loads after clicking complaint link
            if complaint_clicked:
                time.sleep(3)
            
            # Handle Document Selection Menu if present
            if "Document Selection Menu" in self.driver.page_source:
                logger.info("Document Selection Menu detected. Processing...")
                self._handle_document_selection_menu(document_number)
            
            # Get cost and page count from receipt page
            cost, page_count = self._get_document_cost_and_page_count()
            
            if cost is None:
                return DownloadResult(
                    success=False,
                    case_url=case_url,
                    error_message="Could not retrieve document cost information"
                )
            
            logger.info(f"Document cost: ${cost:.2f}, Page count: {page_count}")
            
            # Check if cost is within threshold
            if cost > self.MAX_COST_THRESHOLD:
                return DownloadResult(
                    success=False,
                    case_url=case_url,
                    page_count=page_count,
                    cost=cost,
                    skipped_reason=f"Cost ${cost:.2f} exceeds threshold of ${self.MAX_COST_THRESHOLD:.2f}"
                )
            
            # Download the PDF
            if output_filename is None:
                # Generate filename from case URL
                case_id = self._extract_case_id_from_url(case_url)
                output_filename = f"case_{case_id}_doc_{document_number}.pdf"
            
            output_path = self.output_dir / output_filename
            
            download_success = self._download_pdf(output_path)
            
            if download_success:
                logger.info(f"Successfully downloaded PDF to: {output_path}")
                
                # Upload to GCS if enabled
                gcs_path = None
                if self.upload_to_gcs and self.gcs_bucket_name:
                    try:
                        # Use the same filename in GCS, optionally with a path prefix
                        gcs_destination = f"downloaded_docs/{output_filename}"
                        gcs_path = gcs_uploader.upload_file_to_gcs(
                            file_path=output_path,
                            bucket_name=self.gcs_bucket_name,
                            destination_name=gcs_destination,
                        )
                        logger.info(f"Uploaded PDF to GCS: {gcs_path}")
                    except Exception as e:
                        logger.warning(f"Failed to upload PDF to GCS: {e}", exc_info=True)
                        # Don't fail the download if GCS upload fails
                
                return DownloadResult(
                    success=True,
                    case_url=case_url,
                    file_path=str(output_path),
                    page_count=page_count,
                    cost=cost,
                    gcs_path=gcs_path,
                )
            else:
                return DownloadResult(
                    success=False,
                    case_url=case_url,
                    error_message="Failed to download PDF file"
                )
                
        except Exception as e:
            logger.error(f"Error processing case {case_url}: {e}", exc_info=True)
            return DownloadResult(
                success=False,
                case_url=case_url,
                error_message=str(e)
            )
    
    def _process_docket_report_row(self) -> bool:
        """
        Scan the first row of the Docket Report table.
        If the text contains 'complaint', click the link to proceed.
        
        Returns:
            True if complaint link was clicked, False otherwise
        """
        try:
            logger.info("Checking Docket Report table for Complaint...")

            # Wait for the table to load
            self.wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, "//table[.//td[contains(text(), 'Docket Text')]]//tr")
                )
            )
            
            # Find all rows in the table
            rows = self.driver.find_elements(
                By.XPATH, "//table[.//td[contains(text(), 'Docket Text')]]//tr"
            )
            
            if len(rows) < 2:
                logger.info("Table does not contain data rows.")
                return False
            
            # Get the first data row (index 1, since 0 is header)
            first_data_row = rows[1]
            
            # Extract the 'Docket Text' (3rd column)
            try:
                docket_text_element = first_data_row.find_element(By.XPATH, "./td[3]")
                docket_text = docket_text_element.text.lower()
                logger.info(f"First row text found: {docket_text[:50]}...")
            except NoSuchElementException:
                logger.warning("Could not find Docket Text column in the first row.")
                return False
            
            # Check if it contains "complaint"
            if "complaint" in docket_text:
                logger.info("Match confirmed: 'Complaint' found.")
                
                # Find and click the link in the Document Number column (2nd column)
                try:
                    doc_link = first_data_row.find_element(By.XPATH, "./td[2]//a")
                    doc_link.click()
                    logger.info("Clicked complaint link.")
                    return True
                except NoSuchElementException:
                    logger.warning("Complaint text found, but no hyperlink was present.")
                    return False
            else:
                logger.info("The first row is not a Complaint. Skipping.")
                return False
                
        except Exception as e:
            logger.error(f"Error processing docket report: {e}")
            return False
    
    def _handle_document_selection_menu(self, document_number: int):
        """
        Handle the Document Selection Menu by unchecking all attachments
        and selecting only the main document.
        """
        try:
            # Wait for the document selection menu to load (For 10 seconds)
            self.wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, "//input[@type='checkbox']")
                )
            )

            # Uncheck all checkboxes
            checkboxes = self.driver.find_elements(By.XPATH, "//input[@type='checkbox']")
            for box in checkboxes:
                if box.is_selected():
                    box.click()
            
            # Find and select the main document checkbox
            try:
                main_doc_checkbox = self.driver.find_element(
                    By.XPATH, f"//a[contains(text(),'{document_number}')]/preceding::input[@type='checkbox'][1]"
                )
                if not main_doc_checkbox.is_selected():
                    main_doc_checkbox.click()
                logger.info(f"Selected main document checkbox for document #{document_number}")
            except NoSuchElementException:
                logger.warning(f"Main document checkbox not found for document #{document_number}")
            
            # Click "View Selected"
            view_selected_button = self.driver.find_element(
                By.XPATH, "//input[@value='View Selected']"
            )
            view_selected_button.click()
            logger.info("Clicked 'View Selected' button")
            
        except Exception as e:
            logger.error(f"Error handling document selection menu: {e}")
    
    def _get_document_cost_and_page_count(self) -> Tuple[Optional[float], Optional[int]]:
        """
        Extract cost and page count from the PACER Transaction Receipt page.
        
        Returns:
            Tuple of (cost, page_count) or (None, None) if not found
        """
        try:
            # Wait for receipt table to load
            self.wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, "//th[contains(., 'Cost')]/following-sibling::td[1]")
                )
            )
            cost_element = self.driver.find_element(
                By.XPATH, "//th[contains(., 'Cost')]/following-sibling::td[1]"
            )
            
            page_element = self.driver.find_element(
                By.XPATH, "//th[contains(., 'Billable Pages')]/following-sibling::td[1]"
            )
            
            cost_text = cost_element.text.strip().replace('$', '').replace(',', '')
            page_text = page_element.text.strip().replace(',', '')
            
            cost = float(cost_text)
            page_count = int(float(page_text))  # Handle cases where it might be a float
            
            return cost, page_count
            
        except (NoSuchElementException, ValueError) as e:
            logger.warning(f"Could not extract cost/page count: {e}")
            return None, None
    
    def _download_pdf(self, output_path: Path) -> bool:
        """
        Download the PDF from the current page.
        
        Args:
            output_path: Path where the PDF should be saved
            
        Returns:
            True if download successful, False otherwise
        """
        try:
            # Try to find "View Document" button and click it
            try:
                view_doc_button = self.driver.find_element(
                    By.XPATH, "//input[@value='View Document']"
                )
                view_doc_button.click()
                logger.info("Clicked 'View Document' button")
                
                # Wait for iframe or get current URL
                time.sleep(2)
                iframe_element = self.wait.until(
                    EC.presence_of_element_located(
                        (By.XPATH, "//iframe[contains(@src, 'show_temp.pl')]")
                    )
                )
                relative_url = iframe_element.get_attribute("src")
                absolute_url = urljoin(self.driver.current_url, relative_url)
                pdf_url = absolute_url
                referer = self.driver.current_url
                
            except (NoSuchElementException, TimeoutException):
                # Last resort: use current URL as PDF URL
                pdf_url = self.driver.current_url
                referer = self.driver.current_url
                logger.info(f"Using current URL as PDF URL: {pdf_url}")
            
            # Update session cookies from driver (in case they changed)
            selenium_cookies = self.driver.get_cookies()
            for cookie in selenium_cookies:
                self.session.cookies.set(cookie['name'], cookie['value'])
            
            # Get user agent from driver
            user_agent = self.driver.execute_script("return navigator.userAgent;")
            
            # Set headers
            headers = {
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.5",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
                "Referer": referer,
            }
            
            # Download the PDF
            logger.info(f"Downloading PDF from: {pdf_url}")
            response = self.session.get(pdf_url, headers=headers, stream=True, timeout=30)
            response.raise_for_status()
            
            # Save the file
            with open(output_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            
            logger.info(f"PDF saved to: {output_path}")
            return True
            
        except Exception as e:
            logger.error(f"Error downloading PDF: {e}", exc_info=True)
            return False
    
    def _extract_case_id_from_url(self, url: str) -> str:
        """Extract case ID from PACER case URL."""
        # Try to extract case ID from URL parameters
        match = re.search(r'[?&](\d+)', url)
        if match:
            return match.group(1)
        # Fallback: use a hash of the URL
        return str(abs(hash(url)))[:8]
    
    def download_multiple(
        self,
        case_urls: List[str],
        document_number: int = 1,
        output_dir: Optional[str] = None,
    ) -> List[DownloadResult]:
        """
        Download PDFs from multiple case URLs.
        
        Args:
            case_urls: List of PACER case URLs
            document_number: Document number to download for each case (default: 1)
            output_dir: Optional output directory (overrides instance default)
            
        Returns:
            List of DownloadResult objects
        """
        if output_dir:
            original_output_dir = self.output_dir
            self.output_dir = Path(output_dir)
            self.output_dir.mkdir(parents=True, exist_ok=True)
        
        results = []
        for i, case_url in enumerate(case_urls, 1):
            logger.info(f"Processing case {i}/{len(case_urls)}: {case_url}")
            result = self.download_document(case_url, document_number)
            results.append(result)
            
            # Small delay between downloads
            if i < len(case_urls):
                time.sleep(2)
        
        if output_dir:
            self.output_dir = original_output_dir
        
        return results
    
    def close(self):
        """Close the browser and cleanup resources."""
        if self.driver:
            logger.info("Closing browser...")
            self.driver.quit()
            self.driver = None
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.close()