from pathlib import Path
from pprint import pprint
from datetime import datetime, timezone
from time import mktime
from glob import iglob, glob
import os, sys, subprocess, shlex, re
import myx_classes
import myx_audible
import myx_utilities
import myx_mam
import myx_args
import myx_hints
import myx_jsonlog
import myx_library
import myx_notify
import myx_names
import csv
import httpx

#Main Functions
def buildTreeFromLog(files, logfile, cfg):
    #Variables
    allFiles=[]
    matchedFiles=[]
    unmatchedFiles=[]

    #Config variables
    dryRun = bool(cfg.get("Config/flags/dry_run"))
    verbose = bool(cfg.get("Config/flags/verbose"))
    no_cache = bool(cfg.get("Config/flags/no_cache"))
    ebooks = bool(cfg.get("Config/flags/ebooks"))

    #read from the logfile - generate book files from there
    book={}
    inputFile=files
    if os.path.exists(inputFile):        
        with open(inputFile, newline="", errors='ignore', encoding='utf-8',) as csv_file:
            try:
                i = 1
                fields=myx_utilities.getLogHeaders()
                reader = csv.DictReader(csv_file, fieldnames=fields)
                for row in reader:
                    ##Create a new Book
                    #print (f"Reading row {i}")
                    if (i > 1):
                        f = str(row["file"])
                        fullpath=str(row["file"])
                        #the CSV holds the strings "True"/"False": bool("False") is True, so compare the text
                        bf=myx_classes.BookFile(f, fullpath, str(row["sourcePath"]), str(row["mediaPath"]), isHardlinked=(str(row["isHardLinked"]).lower() == "true"))
                        
                        #parse authors and series
                        bf.ffprobeBook = myx_classes.Book(asin=str(row["id3-asin"]), title=str(row["id3-title"]), subtitle=row["id3-subtitle"], publisher=row["id3-publisher"], length=row["id3-length"], duration=row["id3-duration"], language=row["id3-language"])
                        bf.isMatched = (str(row["isMatched"]).lower() == "true")
                        bf.ffprobeBook.setAuthors(row["id3-authors"])
                        bf.ffprobeBook.setNarrators(row["id3-narrators"])
                        bf.ffprobeBook.setSeriesFromLog(row.get("id3-series", ""), row["id3-seriesparts"])

                        #does this book exist?
                        hashKey=myx_utilities.getHash(f"{i}-{row['book']}")
                        if (hashKey in book):
                            #print (f"{str(row["book"])} exists, just adding the file {bf.file}")
                            book[hashKey].files.append(bf)
                        else:
                            book[hashKey]= myx_classes.MAMBook(str(row["book"]))
                            book[hashKey].metadata = (str(row["metadatasource"]))
                            book[hashKey].paths = (str(row["paths"]))
                            book[hashKey].isMatched = (str(row["isMatched"]).lower() == "true")
                            book[hashKey].files.append(bf)
                            book[hashKey].ffprobeBook = book[hashKey].files[0].ffprobeBook
                            #an ASIN in the input log is an explicit instruction (fix.csv): authoritative, even
                            #when the id3 title/author disagree with the Audible product
                            if myx_hints.isAsin(row["id3-asin"]):
                                book[hashKey].pinnedAsin = str(row["id3-asin"]).strip().upper()

                            if book[hashKey].isMatched:
                                if book[hashKey].metadata == "audible":
                                    book[hashKey].bestAudibleMatch = myx_classes.Book(asin=str(row["adb-asin"]), title=str(row["adb-title"]), subtitle=row["adb-subtitle"], publisher=row["adb-publisher"], length=row["adb-length"], duration=row["adb-duration"], language=row["adb-language"])
                                    book[hashKey].bestAudibleMatch.setAuthors(row["adb-authors"])
                                    book[hashKey].bestAudibleMatch.setNarrators(row["adb-narrators"])
                                    book[hashKey].bestAudibleMatch.setSeries(row["adb-seriesparts"])                                
                                elif book[hashKey].metadata == "mam":
                                    book[hashKey].bestMAMMatch = myx_classes.Book(asin=str(row["mam-asin"]), title=str(row["mam-title"]), subtitle=row["mam-subtitle"], publisher=row["mam-publisher"], length=row["mam-length"], duration=row["mam-duration"], language=row["mam-language"])
                                    book[hashKey].bestMAMMatch.setAuthors(row["mam-authors"])
                                    book[hashKey].bestMAMMatch.setNarrators(row["mam-narrators"])
                                    book[hashKey].bestMAMMatch.setSeries(row["mam-seriesparts"])                                

                    i += 1
            except csv.Error as e:
                print(f"file {inputFile}: {e}") 

        #Process the books, for the most part this is run, because id3 info is bad/empty
        for b in book.keys():
            #try and match again, the assumption, is that the log has the right information
            #TODO: Check if the file has been processed before, if so skip
            book[b].applyHints(cfg)
            if ((no_cache) or book[b].refresh or (not book[b].isCached("book", cfg))):
                #file hasn't been processed, but do we need to do a metadata lookup?
                allFiles.append(book[b])
                myx_jsonlog.begin(book[b])
                if (book[b].isMatched):
                    print(f"Processing: {book[b].name}... already matched!")
                    #already matched, don't redo the search/matching
                    matchedFiles.append (book[b])
                else:
                    print(f"Processing: {book[b].name}... {book[b].metadata}")

                    #Search MAM record
                    bf = book[b].files[0]
                    
                    #Search Audible using the provided id3 metadata in the input file
                    if (not ebooks):
                        book[b].getAudibleBooks(httpx, book[b].ffprobeBook, cfg)
                        if (book[b].bestAudibleMatch is not None):
                            book[b].metadata = "audible"                    

                    print (f"Found {len(book[b].mamMatches)} MAM matches, {len(book[b].audibleMatches)} Audible Matches")
                    myx_utilities.printDivider()

                    #if matched, add to matchedFiles
                    if book[b].matchFound():
                        book[b].isMatched=True
                        matchedFiles.append(book[b])
                        
                    else:
                        unmatchedFiles.append(book[b])
            else:
                print (f"Skipping {book[b].name}, already processed...")

        #         #Create Hardlinks
        print (f"\nCreating Hardlinks for {len(matchedFiles)} matched books")
        for mb in matchedFiles:
            hardlinkUnlessFiled(mb, cfg)

            #the processed-book marker never expires: write it only when the book is actually in the library
            if (not dryRun) and shouldWriteProcessedMarker(mb):
                mb.cacheMe("book", str(book[b]), cfg)
            elif not dryRun:
                print(f"Not marking {mb.name} as processed: filing failed; it will be retried next run")

            myx_utilities.printDivider()
        
        #Logging processed files
        print (f"\nLogging {len(allFiles)} processed books")
        myx_utilities.logBooks(logfile, allFiles, cfg)      
        writeJsonLog(cfg, logfile, allFiles, matchedFiles)

        print(f"\nCompleted processing {len(allFiles)} books. {len(matchedFiles)}/{len(unmatchedFiles)} match/unmatch ratio.", end=" ")                 
        print("\n\n")    
    else:
        print(f"Your input file {inputFile} is invalid. Please check and try again!")
        return False

    return True

def buildTreeFromHybridSources(path, mediaPath, files, logfile, cfg):
    #Variables
    allFiles=[]
    multiBookCollections=[]
    normalBooks=[]
    matchedFiles=[]
    unmatchedFiles=[]

    #config variables
    format = files
    metadata = cfg.get("Config/metadata")
    dryRun = bool(cfg.get("Config/flags/dry_run"))
    ebooks = bool(cfg.get("Config/flags/ebooks"))
    multibook = bool(cfg.get("Config/flags/multibook"))
    verbose = bool(cfg.get("Config/flags/verbose"))
    no_cache = bool(cfg.get("Config/flags/no_cache"))
    last_scan = cfg.get("Config/last_scan", "")
    last_run = 0

    #if last_scan exists, get the gmtime
    if os.path.exists(last_scan):
        last_run = os.path.getmtime (last_scan)

    #grab all files and put it in allFiles
    #if there were no patters provided, grab ALL known audiobooks, currently these are M4B and MP3 files
    #find all files that fit the pattern
    for f in format:
        pattern = f.translate({ord('['):'[[]', ord(']'):'[]]'})
        print (f"Looking for {f} from {path}")
        allFiles.extend(iglob(f, root_dir=path, recursive=True))

    #Print how many files were found...
    #print (f"Found {len(allFiles)} files to process...\n\n")

    print (f"Building tree from Hybrid Sources:\nSource:{path}\nMedia:{mediaPath}\nLog:{logfile}\n")
    book={}

    #Let's assume that all books are folders, so a file has a parent folder
    print (f"Scanning {len(allFiles)} downloaded since {datetime.fromtimestamp(last_run)}, please wait...")
    #print(f"\nCategorizing books from {len(allFiles)} files, please wait...\n")
    hints = myx_hints.getHints(cfg) if last_run else {}
    # last_scan picks which *releases* are new. Include every file of a hot release so a later
    # disc is not dropped (duration/dedupe see the whole book).
    hot = hotGroupingKeys(allFiles, path, mediaPath, last_run, hints, multibook) if last_run else None
    for f in allFiles:
        fullpath = os.path.join(path, f)
        bf=myx_classes.BookFile(f, fullpath, path, mediaPath)
        key=bookGroupingKey(bf, multibook)
        if hot is not None and key not in hot:
            continue
        bf.ffprobe(key)

        #if the book exists, this must be multi-file book, append the files
        hashKey=myx_utilities.getHash(str(key))
        if hashKey in book:
            book[hashKey].files.append(bf)
        else:
            book[hashKey]=myx_classes.MAMBook(key)
            book[hashKey].ffprobeBook=bf.ffprobeBook
            book[hashKey].isSingleFile=(multibook) or (bf.hasNoParentFolder())
            book[hashKey].files.append(bf)
            book[hashKey].metadata = "id3"

        #add books from multi-book collections
        for mbc in multiBookCollections:
            for f in mbc.files:
                print (f"Adding {f.file} as a new book", end="\r")
                key=str(os.path.basename(f.file))
                hashKey=myx_utilities.getHash(key)
                book[hashKey]=myx_classes.MAMBook(key)
                f.ffprobeBook.title=""
                book[hashKey].ffprobeBook=f.ffprobeBook
                book[hashKey].isSingleFile=True
                book[hashKey].files.append(f)

    # a later disc under last_scan pulled its older siblings in: re-process even if the
    # release was cached when only the first disc existed. All-new releases still use isCached.
    if last_run:
        for mb in book.values():
            try:
                mb.scanTriggered = any(os.path.getmtime(f.fullPath) <= last_run for f in mb.files)
            except OSError:
                mb.scanTriggered = True

    #for multi-file folders/book - check if there are any multi-book collections
    if multibook:
        print(f"\nCategorized {len(allFiles)} files into books - multibook is on")
    else:
        normalCount = len(book) - len(multiBookCollections)
        print(f"\nCategorized {len(allFiles)} files into {normalCount} normal books, and {len(multiBookCollections)} multi-book collections")
        myx_utilities.printDivider()

    #OK, now that you have categorized the files, we can start processing them
    #At this point all Book files should have already been probed

    #Find Book Matches from MAM and Audible
    print(f"\nPreparing to process {len(book)} books...\n")
    for b in book.keys():    
        #if this book has not been processed before AND it is not a multibook collection
        #print (f"Book: {b} isCached: {book[b].isCached('book')}")
        #hints are looked up now that every file of the release is known (a hint may be keyed by any file path)
        book[b].applyHints(cfg)
        if ((no_cache) or book[b].refresh or getattr(book[b], "scanTriggered", False)
                or (not book[b].isCached("book", cfg))):
            #process the book
            print(f"Processing: {book[b].name}...")
            normalBooks.append(book[b])            
            myx_jsonlog.begin(book[b])
            #Process these books the same way, essentially based on the first book in the file list
            bf = book[b].files[0]

            #get MAM first, check if it's a foreign book
            isForeignBook = False
            if ((metadata == "mam") or (metadata == "mam-audible")):
                book[b].getMAMBooks(cfg, bf)
                if (book[b].bestMAMMatch is not None):
                    book[b].metadata = "mam"
                    isForeignBook = (book[b].bestMAMMatch.language.lower() !=  "english")
            
            #Audible search only if this is not ebooks/multibook and metadatasource includes audible, otherwise MAM search is enough
            if (not ebooks) and ('audible' in metadata):
                if isForeignBook:
                    #if bestMAMMatch is a foreign book, getAudible using MAM Metadata
                    book[b].getAudibleBooks(httpx, book[b].bestMAMMatch, cfg)
                    if (book[b].bestAudibleMatch is not None):
                        book[b].metadata = "audible"
                else:
                    id3BestMatch = None
                    mamBestMatch = None
                    if (metadata == "mam-audible") and ((not multibook) and (not myx_utilities.isMultiBookCollection(book[b].files[0].file))):
                        mamBestMatch = book[b].getAudibleBooks(httpx, book[b].bestMAMMatch, cfg)
                    else:
                        #This is not a foreign book, do an Audible Search using id3 values first   
                        id3BestMatch = book[b].getAudibleBooks(httpx, book[b].ffprobeBook, cfg)

                    if (mamBestMatch is not None) or (id3BestMatch is not None):
                        book[b].metadata = "audible" 
                                
                    #if this book is NOT a multibook, try MAM metadata search, if this is a collection, ignore MAM
                    # if (not multibook) and (not myx_utilities.isMultiBookCollection(book[b].files[0].file)):
                    #     if (id3BestMatch is None):
                    #         #A match was not found, so try and perform a match based on MAM metadata
                    #         mamBestMatch = book[b].getAudibleBooks(httpx, book[b].bestMAMMatch, cfg)

                    #         if (mamBestMatch is not None):
                    #             book[b].metadata = "audible" 
                    #             # #Override mamBest match if id3 has higher match rate, or if MAM didn't match
                    #             # if (id3BestMatch is not None) and (mamBestMatch is not None):
                    #             #     #A match was found using either metadata
                    #             #     if id3BestMatch.matchRate > mamBestMatch.matchRate:
                    #             #         #Replace bestAudibleMatch with the better matchrate
                    #             #         book[b].bestAudibleMatch = id3BestMatch
                    #             #     else:
                    #             #         book[b].bestAudibleMatch = mamBestMatch
                    #             # elif (id3BestMatch is not None) and (mamBestMatch is None):
                    #             #     #Replace bestAudibleMatch with the better matchrate
                    #             #     book[b].bestAudibleMatch = id3BestMatch
                    #     else:
                    #         book[b].metadata = "audible" 
                    # else:
                    #     #this is multibook so audible only
                    #     if id3BestMatch is not None:
                    #         book[b].metadata = "audible" 

            print (f"Found {len(book[b].mamMatches)} MAM matches, {len(book[b].audibleMatches)} Audible Matches")
            myx_utilities.printDivider()
                
            #if matched, add to matchedFiles
            if book[b].matchFound():
                book[b].isMatched=True
                matchedFiles.append(book[b])
            else:
                unmatchedFiles.append(book[b])

        else:
            print(f"Skipping: {book[b].name}...")
        
    #Create Hardlinks
    print (f"\nCreating Hardlinks for {len(matchedFiles)} matched books\n")
    for mb in matchedFiles:
        hardlinkUnlessFiled(mb, cfg)
        #the processed-book marker never expires: write it only when the book is actually in the library
        if (not dryRun) and shouldWriteProcessedMarker(mb):
            mb.cacheMe("book", str(book[b]), cfg)
        elif not dryRun:
            print(f"Not marking {mb.name} as processed: filing failed; it will be retried next run")

        myx_utilities.printDivider()

    #Logging processed files
    print (f"\nLogging {len(normalBooks)} processed books")
    myx_utilities.logBooks(logfile, normalBooks, cfg)  
    writeJsonLog(cfg, logfile, normalBooks, matchedFiles)

    print(f"Completed processing {len(normalBooks)} books. {len(matchedFiles)}/{len(normalBooks) - len(matchedFiles)} match/unmatch ratio.")
    myx_utilities.printDivider()


    return True


RUN_STARTED = datetime.now(timezone.utc)


def jsonLogPath(cfg, logfile):
    """Where --json-log writes: an explicit path, or booktree_log_<timestamp>.jsonl next to the CSV."""
    setting = cfg.get("Config/json_log")
    if not setting:
        return None
    if isinstance(setting, str) and setting not in ("1", "true", "True"):
        return setting
    return os.path.splitext(logfile)[0] + ".jsonl"


#Totals over every Config/paths entry of this run, for the end-of-run notification and the ABS scan trigger.
RUN_SUMMARY = {"books": 0, "matched": 0, "unmatched": 0, "hardlinked_files": 0, "unmatched_names": [], "csv": None,
               "dry_run": False, "error": None}


def noteRunTotals(cfg, logfile, books, matched):
    RUN_SUMMARY["books"] += len(books)
    RUN_SUMMARY["matched"] += len(matched)
    RUN_SUMMARY["unmatched"] += len(books) - len(matched)
    RUN_SUMMARY["hardlinked_files"] += sum(1 for b in books for f in b.files if f.isHardlinked)
    matchedIds = {id(b) for b in matched}
    RUN_SUMMARY["unmatched_names"].extend(str(getattr(b, "name", b)) for b in books if id(b) not in matchedIds)
    RUN_SUMMARY["csv"] = logfile
    RUN_SUMMARY["dry_run"] = bool(cfg.get("Config/flags/dry_run"))


def bookGroupingKey(bf, multibook=False):
    """The dict key for a scanned file: filename when multibook or the file sits at the source root,
    otherwise the release folder (walking past cd/disc/part parents so discs of one book stay together)."""
    if multibook or bf.hasNoParentFolder():
        return bf.getFileName()
    return myx_names.groupingName(bf.fullPath, bf.sourcePath, bf.getParentFolder())


def hotGroupingKeys(allFiles, path, mediaPath, last_run, hints, multibook=False):
    """Grouping keys that have at least one file newer than last_scan or a --refresh/--pin hint."""
    hot = set()
    for f in allFiles:
        fullpath = os.path.join(path, f)
        try:
            newer = os.path.getmtime(fullpath) > last_run
        except OSError:
            continue
        if newer or refreshRequested(hints, fullpath, path):
            bf = myx_classes.BookFile(f, fullpath, path, mediaPath)
            hot.add(bookGroupingKey(bf, multibook))
    return hot


def refreshRequested(hints, fullpath, root):
    """True when a --refresh/--pin hint names this file, its release folder or a path covering it: such a release
    is processed even when it is older than Config/last_scan (the operator is asking for it now)."""
    if not hints:
        return False
    names = [os.path.basename(fullpath), os.path.basename(os.path.dirname(fullpath))]
    release = myx_names.groupingName(fullpath, root, names[1] or names[0])
    if release not in names:
        names.append(release)
    for name in names:
        hint = myx_hints.findHint(hints, name, [fullpath], root)
        if hint and hint.get("refresh"):
            return True
    return False


def shouldWriteProcessedMarker(mb):
    """True when the never-expiring `__cache__/book` marker may be written.

    A failed hardlink (typical: `source_path` and `media_path` on different filesystems, EXDEV) used to
    cache the book anyway; the next run skipped it and the files never reached the library. Deduped books
    (`alreadyFiled`) are already in a library and should stay marked processed."""
    if getattr(mb, "alreadyFiled", None):
        return True
    return bool(mb.files) and all(f.isHardlinked for f in mb.files)


def hardlinkUnlessFiled(mb, cfg):
    """Create the book's hardlinks (and OPF) unless Config/dedupe_roots says the same files are already filed in a
    library; then the book is only reported. A release the operator asked for (--refresh/--pin) is always filed:
    the copy already in the library is most likely the wrong match being corrected. Returns True when hardlinks were
    attempted."""
    folder = None
    if not getattr(mb, "refresh", False):
        try:
            folder = myx_library.alreadyFiled(cfg, [f.fullPath for f in mb.files])
        except Exception as e:              # noqa: BLE001 - dedupe is a convenience; never block the hardlinks over it
            print(f"Dedupe check skipped for {mb.name}: {type(e).__name__}")
    if folder:
        mb.alreadyFiled = folder
        mb.selectMetadataBook()             # the CSV `paths` column is computed from it, hardlinked or not
        print(f"Already in the library at {folder}; not hardlinking {mb.name}")
        return False
    mb.createHardLinks(cfg)
    return True


def writeJsonLog(cfg, logfile, books, matched):
    """Additive: the JSON log must never change the outcome of a run, so any failure here is reported, not raised."""
    myx_jsonlog.end()
    myx_hints.warnUnusedRefresh(cfg)
    try:
        noteRunTotals(cfg, logfile, books, matched)
    except Exception as e:                  # noqa: BLE001 - the summary feeds notifications only
        print(f"Run totals could not be updated: {type(e).__name__}")
    path = jsonLogPath(cfg, logfile)
    if not path:
        return
    try:
        run_id = os.path.splitext(os.path.basename(logfile))[0].replace("booktree_log_", "")
        records = [myx_jsonlog.record(b, cfg, run_id) for b in books]
        hardlinked = sum(1 for b in books for f in b.files if f.isHardlinked)
        records.append(myx_jsonlog.runRecord(run_id, RUN_STARTED, cfg, books, len(matched), hardlinked, logfile))
        myx_jsonlog.write(path, records)
        print(f"JSON log written to {path}")
    except Exception as e:
        print(f"JSON log could not be written to {path}: {e}")


#Exit codes, so that callers (hooks, timers) can tell a failed run from a clean one:
#0 every configured path was processed; 1 an unhandled error (traceback printed); 2 a configuration or input problem
#(config file, paths, hints file, MAM session); 130 interrupted.
EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_INTERRUPTED = 0, 1, 2, 130
CURRENT_LOGFILE = None      # the CSV of the run in progress, for the failure record


def main(cfg):
    global CURRENT_LOGFILE
    #make sure log_path and cache path exists
    log_path=myx_utilities.getLogPath(cfg)

    #create the logfile
    logfile=os.path.join(os.path.abspath(log_path),f"booktree_log_{datetime.now().strftime('%Y%m%d%H%M%S')}.csv")
    CURRENT_LOGFILE = logfile

    failed = 0
    for paths in cfg.get("Config/paths"):        # validated in run(): a non-empty list of objects
        #validate that source_path and media_path exists
        files=paths["files"]
        path=paths["source_path"]
        mediaPath=paths["media_path"]

        if (os.path.exists(path) and os.path.exists(mediaPath)):
            #build tree from identified sources
            if (cfg.get("Config/metadata") == "log"):
                ok = buildTreeFromLog(files, logfile, cfg)
            else:
                ok = buildTreeFromHybridSources(path, mediaPath, files, logfile, cfg)
            if not ok:
                failed += 1
        else:
            print(f"Your source and media paths are invalid. Please check and try again!\nSource:{path}\nMedia:{mediaPath}")
            failed += 1

    return EXIT_USAGE if failed else EXIT_OK


def writeFailureRecord(cfg, code, error):
    """--json-log only: a final run record naming the exit code and the error, so a consumer of the JSON log can
    see that the run did not complete. Best effort; never raises."""
    try:
        if cfg is None or CURRENT_LOGFILE is None:
            return
        path = jsonLogPath(cfg, CURRENT_LOGFILE)
        if not path:
            return
        run_id = os.path.splitext(os.path.basename(CURRENT_LOGFILE))[0].replace("booktree_log_", "")
        rec = myx_jsonlog.runRecord(run_id, RUN_STARTED, cfg, [], 0, 0, CURRENT_LOGFILE, exit_code=code)
        rec["error"] = error
        myx_jsonlog.write(path, [rec])
    except Exception:
        pass


def run():
    """Parse arguments, validate the configuration, process every path; returns the exit code."""
    if not sys.version_info > (3, 10):
        print ("booktree requires python 3.10 or higher. Please upgrade your version")
        return EXIT_USAGE

    #process commandline arguments (argparse itself exits with 2 on a usage error)
    myx_args.params = myx_args.importArgs()

    #check if config files are present
    if (myx_args.params.config_file is None) or (not os.path.exists(myx_args.params.config_file)):
        print(f"\nYour config path is invalid. Please check and try again!\n\tConfig file path:{myx_args.params.config_file}\n")
        return EXIT_USAGE

    try:
        #import config
        cfg = myx_args.Config(myx_args.params)
    except Exception as e:
        print(f"\nThere was a problem reading your config file {myx_args.params.config_file}: {e}\n")
        return EXIT_USAGE

    #from here on the operator can be told how the run ended (Config/notify), whatever the outcome
    try:
        code = runWithConfig(cfg)
    except KeyboardInterrupt:
        writeFailureRecord(cfg, EXIT_INTERRUPTED, "interrupted")
        finish(cfg, EXIT_INTERRUPTED, "interrupted")
        raise
    except Exception as e:
        writeFailureRecord(cfg, EXIT_ERROR, f"{type(e).__name__}: {e}")
        finish(cfg, EXIT_ERROR, f"{type(e).__name__}: {e}")
        raise
    finish(cfg, code)
    return code


def finish(cfg, code, error=None):
    """After the last path: ask Audiobookshelf to scan when hardlinks were made, then notify. Best effort."""
    if error:
        RUN_SUMMARY["error"] = error
    try:
        if code == EXIT_OK:
            myx_library.triggerAbsScan(cfg, RUN_SUMMARY["hardlinked_files"], RUN_SUMMARY["dry_run"], RUN_SUMMARY["matched"])
        myx_notify.send(cfg, RUN_SUMMARY, code)
    except Exception as e:                  # noqa: BLE001 - never change the exit code over a notification
        print(f"Post-run steps skipped: {type(e).__name__}")


def usageError(message):
    RUN_SUMMARY["error"] = message.strip().splitlines()[0] if message.strip() else "configuration error"
    print(message)
    return EXIT_USAGE


def runWithConfig(cfg):
    """Validate the loaded configuration and process every path; returns the exit code."""
    #check metadata source
    metadata = str(cfg.get("Config/metadata") or "")

    #validate the hints file and pins up front: a silently ignored hint would look like a matching failure
    try:
        myx_hints.getHints(cfg)
        problem = myx_hints.validateRemember(cfg)
        if problem:
            return usageError(f"\n{problem}\n")
    except (myx_hints.HintsError, ValueError, OSError) as e:
        #HintsError and JSONDecodeError are both ValueErrors; an unreadable or malformed file is a usage error too
        return usageError(f"\nCould not use the hints: {e}\n")

    #each Config/paths entry must be an object with the three keys main() reads
    entries = cfg.get("Config/paths")
    if not isinstance(entries, list) or not entries or any(
        not isinstance(p, dict) or not {"files", "source_path", "media_path"} <= set(p) for p in entries
    ):
        return usageError("\nConfig/paths must be a non-empty list of objects with files, source_path and media_path. Please check and try again!\n")

    #optional integrations: a typo here would silently mute alerts or skip the scan, so it is checked before the run
    for problem in (myx_notify.validate(cfg), myx_library.validateAbs(cfg), myx_library.validateDedupeRoots(cfg),
                    myx_hints.validatePinLimits(cfg)):
        if problem:
            return usageError(f"\n{problem}\n")

    if ("mam" in metadata):
        #check the cookie
        print ("Checking MAM cookie")
        if not myx_mam.checkMAMCookie(cfg):
            return usageError("\nYour MAM cookie is not valid... please check your session and rerun booktree\n")

    #start the program
    code = main(cfg)
    myx_hints.rememberPins(cfg)             # --remember: pins that matched a release go into the hints file
    if code != EXIT_OK and not RUN_SUMMARY["error"]:
        RUN_SUMMARY["error"] = "a configured path could not be processed"
    return code


if __name__ == "__main__":
    try:
        code = run()
    except KeyboardInterrupt:
        print("\nInterrupted")
        code = EXIT_INTERRUPTED
    except Exception:
        import traceback
        traceback.print_exc()
        code = EXIT_ERROR
    sys.exit(code)






        






        
        


 


