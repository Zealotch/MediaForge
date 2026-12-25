import sys

with open('ui/main_window.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

new_lines = []
skip = False
for i, line in enumerate(lines):
    if line.strip() == 'def on_analyze_finished(self, media_info: MediaInfo):':
        skip = True
        
        # INSERT NEW LOGIC
        new_logic = '''    def on_analyze_finished(self, media_info: MediaInfo):
        self.current_media = media_info
        self.progress_bar.setVisible(False)
        self.btn_analyze.setEnabled(True)
        self.status_label.setText("Ready")
        self.status_label.setStyleSheet("color: green;")
        
        self.lbl_title.setText(f"Title: {media_info.title}")
        
        if media_info.is_playlist and media_info.playlist_info:
            pl = media_info.playlist_info
            self.lbl_channel.setText(f"Uploader: {pl.uploader}")
            self.lbl_duration.setText(f"Type: {pl.type.capitalize()}")
            unavail_str = f" ({pl.unavailable_items} unavailable)" if pl.unavailable_items > 0 else ""
            self.lbl_playlist.setText(f"Items: {pl.total_items}{unavail_str}")
            self.status_label.setText("Playlist Ready")
            self.lbl_playlist.setVisible(True)
            self.format_selector.setVisible(False)
            
            self.content_stack.setCurrentIndex(2) # Playlist Widget
            self.playlist_widget.load_playlist(media_info)
            self.btn_download.setVisible(False)
            self.btn_add_queue.setVisible(True)
            self.btn_add_queue.setEnabled(True)
        else:
            self.lbl_channel.setText(f"Channel: {media_info.channel or media_info.uploader}")
            try:
                m, s = divmod(media_info.duration, 60)
                h, m = divmod(m, 60)
                dur_str = f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"
            except:
                dur_str = "Unknown"
            self.lbl_duration.setText(f"Duration: {dur_str}")
            self.lbl_playlist.setVisible(False)
            self.format_selector.setVisible(True)
            self.format_selector.set_media_info(media_info)
            self.btn_download.setVisible(True)
            self.btn_add_queue.setVisible(False)
            
            if not self.format_selector.combo_format.count():
                self.btn_download.setEnabled(False)
                self.status_label.setText("Ready (No valid formats found)")
            else:
                self.btn_download.setEnabled(True)
                
            self.content_stack.setCurrentIndex(1)
        
        if media_info.thumbnail:
            self.lbl_thumbnail.setText("Loading...")
            self.thumbnail_thread = ThumbnailThread(media_info.id, media_info.thumbnail)
            self.thumbnail_thread.finished_signal.connect(self.on_thumbnail_finished)
            self.thumbnail_thread.start()
        else:
            self.lbl_thumbnail.setText("No Image")

    def on_thumbnail_finished(self, success, data_or_err):
        if success:
            pixmap = QPixmap()
            if pixmap.loadFromData(data_or_err):
                scaled = pixmap.scaled(160, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.lbl_thumbnail.setPixmap(scaled)
                return
            if HAS_PIL:
                try:
                    image = Image.open(io.BytesIO(data_or_err))
                    image = image.convert("RGBA")
                    data = image.tobytes("raw", "RGBA")
                    qim = QImage(data, image.width, image.height, QImage.Format_RGBA8888)
                    pixmap = QPixmap.fromImage(qim)
                    scaled = pixmap.scaled(160, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    self.lbl_thumbnail.setPixmap(scaled)
                    return
                except Exception as e:
                    print(f"PIL fallback failed: {e}")
        self.lbl_thumbnail.setText("No Image")

    def on_analyze_error(self, short_msg: str, detailed_log: str):
        self.progress_bar.setVisible(False)
        self.btn_analyze.setEnabled(True)
        self.status_label.setText("Analyze failed")
        self.status_label.setStyleSheet("color: red;")
        
        box = QMessageBox(self)
        box.setWindowTitle("Analysis Failed")
        box.setIcon(QMessageBox.Critical)
        box.setText("Failed to analyze the URL.")
        box.setInformativeText(short_msg)
        box.setDetailedText(detailed_log)
        btn_retry = box.addButton("Retry", QMessageBox.AcceptRole)
        box.addButton("Close", QMessageBox.RejectRole)
        
        box.exec()
        if box.clickedButton() == btn_retry:
            self.analyze_url()
        
    def show_details(self):
        if not self.current_media: return
        dlg = QDialog(self)
        dlg.setWindowTitle("Advanced Media Details")
        dlg.resize(500, 400)
        layout = QVBoxLayout(dlg)
        
        tabs = QTabWidget()
        
        # General Tab
        tab_general = QWidget()
        gen_layout = QVBoxLayout(tab_general)
        txt_gen = QTextEdit()
        txt_gen.setReadOnly(True)
        gen_info = (
            f"Title: {self.current_media.title}\\n"
            f"ID: {self.current_media.id}\\n"
            f"Uploader: {self.current_media.uploader}\\n"
            f"Channel: {self.current_media.channel}\\n"
            f"Duration: {self.current_media.duration}s\\n"
            f"Webpage URL: {self.current_media.url}\\n"
            f"Extractor: {self.current_media.extractor}\\n"
            f"Is Live: {self.current_media.is_live}\\n"
        )
        txt_gen.setText(gen_info)
        gen_layout.addWidget(txt_gen)
        tabs.addTab(tab_general, "General")
        
        # Playlist Tab
        if self.current_media.is_playlist and self.current_media.playlist_info:
            tab_pl = QWidget()
            pl_layout = QVBoxLayout(tab_pl)
            txt_pl = QTextEdit()
            txt_pl.setReadOnly(True)
            pl = self.current_media.playlist_info
            pl_info = (
                f"Playlist Title: {pl.title}\\n"
                f"Uploader: {pl.uploader}\\n"
                f"Total Items: {pl.total_items}\\n"
                f"Available Items: {pl.available_items}\\n"
                f"Unavailable Items: {pl.unavailable_items}\\n"
                f"Type: {pl.type}\\n"
            )
            txt_pl.setText(pl_info)
            pl_layout.addWidget(txt_pl)
            tabs.addTab(tab_pl, "Playlist")
            
        # Formats Tab
        if not self.current_media.is_playlist:
            tab_fmt = QWidget()
            fmt_layout = QVBoxLayout(tab_fmt)
            txt_fmt = QTextEdit()
            txt_fmt.setReadOnly(True)
            fmt_lines = []
            for f in self.current_media.formats:
                fmt_lines.append(f"[{f.format_id}] {f.ext} - {f.vcodec}/{f.acodec} - {f.resolution} - {f.fps}fps - {f.bitrate}k - {f.filesize_approx}B")
            txt_fmt.setText("\\n".join(fmt_lines))
            fmt_layout.addWidget(txt_fmt)
            tabs.addTab(tab_fmt, "Formats")
            
        layout.addWidget(tabs)
        
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(dlg.accept)
        layout.addWidget(btn_close, alignment=Qt.AlignRight)
        
        dlg.exec()

    def start_download(self):
        if not self.current_media: return
        
        is_audio = self.format_selector.rb_audio.isChecked()
        format_id = self.format_selector.combo_format.currentData()
        
        audio_format = ""
        if is_audio and "mp3" in self.format_selector.combo_format.currentText().lower():
            audio_format = "mp3"
            
        item = QueueItem(
            queue_id=str(uuid.uuid4()),
            playlist_index=0,
            media_id=self.current_media.id,
            title=self.current_media.title,
            source_url=self.current_media.url,
            mode="Audio" if is_audio else "Video",
            format_id=format_id,
            audio_format=audio_format
        )
        self.queue_manager.add_item(item)
        self.queue_manager.start_queue()
        self.tabs.setCurrentIndex(1) # Switch to Queue tab

    def add_selected_to_queue(self):
        selected = self.playlist_widget.get_selected_items()
        if not selected:
            return
            
        # Default fallback for playlist downloads
        mode = "Video"
        format_id = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
        
        for p_item in selected:
            item = QueueItem(
                queue_id=str(uuid.uuid4()),
                playlist_index=p_item.index,
                media_id=p_item.id,
                title=p_item.title,
                source_url=p_item.url,
                mode=mode,
                format_id=format_id,
                audio_format=""
            )
            self.queue_manager.add_item(item)
            
        self.queue_manager.start_queue()
        self.tabs.setCurrentIndex(1)

    def on_playlist_selection_changed(self, count):
        self.btn_add_queue.setText(f"Add Selected to Queue ({count})")
        self.btn_add_queue.setEnabled(count > 0)
'''
        new_lines.append(new_logic + '\n')
        # We stop processing the old file entirely, the above replaces the rest of the file
        break
        
    if not skip:
        new_lines.append(line)

with open('ui/main_window.py', 'w', encoding='utf-8') as f:
    f.writelines(new_lines)

print("rest of main_window.py rewritten.")
