import os
import sys

sys.path.insert(0, os.path.abspath(".."))

from asc import db, create_app
from asc.mailer import ascmailer
from asc.oMetservice import MetService

from oMailerSmtp import MailerSmtp
from asc.common import *
import re
import os
import arrow  # date manipulation - the ics module returns dates as arrow objects.  So this is needed for the calendar events
from ics import Calendar
import requests


app = create_app()
log = app.logger

try:
    del os.environ['PYTHONHOME']
except KeyError as e:
    print("Pythonhome is not set anyway")
    pass  # don't care if it's not there

print("sys.path is ".format(sys.path))
print("pwd is {}".format(os.getcwd()))
print("pythonpath (in create_app dayend)_ is {}".format(os.environ['PYTHONPATH']))

class Mailer(MailerSmtp):

    def __init__(self,subject=None):
        # super(MailerSmtp, self).__init__(subject)
        super().__init__(subject)
        # now get the values from the database
        smtpkeys = Slot.query.filter(Slot.slot_type == 'SMTP').all()
        for s in smtpkeys:
            print(f'{s.slot_key} / {s.slot_data}')
            if s.slot_key == 'SMTP_SERVER':
                self.smtp_server = s.slot_data
            elif s.slot_key == 'SMTP_PORT':
                self.smtp_port = int(s.slot_data)
            elif s.slot_key == 'SMTP_MAIL_ADDRESS':
                self.smtp_mail_address = s.slot_data
            elif s.slot_key == 'SMTP_PASSWORD':
                print(f'setting password to {s.slot_data}')
                self.smtp_mail_password = s.slot_data

def testmailer():
    """
    Test application class
    :return:
    """
    print("*** Send Test Email ***")
    try:
        msg = Mailer('Test Mailer Subject')
        msg.add_body("Here is the Test Email")
        msg.add_body("</br> It is now " + datetime.datetime.now().strftime('%A %d-%b-%Y %H:%M'))
        msg.add_body("See table below<br>")
        sql = sqltext("""
               select id,pic,landed
               from flights
               limit 5
               """)
        sql = sql.columns(Flight.id,
                          Flight.pic,
                          Flight.landed
                          )
        thisset = db.engine.execute(sql).fetchall()
        dictlist = [x._asdict() for x in thisset]
        dictlist.insert(0, ['ID', 'PIC', 'Landed'])
        msg.add_body_list(dictlist)
        msg.add_recipient('ray@rayburns.nz')
        msg.send()
    except Exception as e:
        print("Error raised :{} {}".format(type(e),str(e)))


def update_auto_readings():
    print("*** Update Auto Meter Readings ***")
    sql = sqltext("""
        select t1.regn 
        from acmeters t0
        join aircraft t1 on t1.id = t0.ac_id 
        where auto_update  = 1
        group by 1
        """)
    rows = db.engine.execute(sql).fetchall()
    common_set_log(log)
    for row in rows:
        create_readings_from_flights(row[0])


def send_one_maintenance_email(address, thelist):
    msg = Mailer('ASC Aircraft tasks due')
    msg.add_body_list(thelist)
    msg.add_recipient(address)
    msg.send()


def send_maintenance_emails():
    print("*** Maintenance Emails ***")
    sql = sqltext("""
    select 
        t1.regn
        from actasks t0
            left outer join aircraft t1 on t1.id = t0.ac_id 
        where warning_days  is NOT NULL 
        and warning_email is not null
        group by 1
    """)
    ac_with_warnings = db.engine.execute(sql).fetchall()
    common_set_log(log)
    emails = []
    for ac in ac_with_warnings:
        thisac = ACMaint(ac[0])
        for t in thisac.tasks:
            if t.warning_days is not None:
                if t.next_due_date - relativedelta(days=t.warning_days) <= datetime.date.today():
                    addresses = re.split(',|;| |\|', t.warning_email)
                    for addr in addresses:
                        if "@" in addr:  # looks like an email and deals with any empty list items.
                            emails.append({'addr': addr,
                                           'ac': ac[0],
                                           'due': t.next_due_date,
                                           'duemsg': t.next_due_message,
                                           'task': t.description, })
    # we now have a list of email messages to send that we want to sort into address
    # order so that we only send each person one email.
    sortedlist = sorted(emails, key=lambda d: (d['addr'], d['ac'], d['due']))
    for s in sortedlist:
        print(s)
    print('Now Processing Sorted list')
    lastaddr = None
    emailtext = []
    emailtext.append(['Regn', 'Task', 'Due', 'Message'])
    for tasks in sortedlist:
        if lastaddr is not None and lastaddr != tasks['addr']:
            send_one_maintenance_email(lastaddr, emailtext)
            emailtext.clear()
            emailtext.append(['Regn', 'Task', 'Due', 'Message'])
        emailtext.append({'ac': tasks['ac'],
                          'task': tasks['task'],
                          'due': tasks['due'],
                          'duemsg': tasks['duemsg']
                          })
        lastaddr = tasks['addr']
    # send the last one
    if len(emailtext) > 1:
        send_one_maintenance_email(lastaddr, emailtext)


def validate_all_readings():
    print("*** Validating Readings ***")
    sql = sqltext("""
        select t1.regn
            from meterreadings t0
            left outer join aircraft t1 on t1.id = t0.ac_id
            group by 1
    """)
    ac_with_readings = db.engine.execute(sql).fetchall()
    for ac in ac_with_readings:
        thisac = ACMaint(ac[0])
        print('Checking {}'.format(thisac.regn))
        for m in thisac.meters:
            print('Checking meter {}'.format(m.meter_name))
            for e in m.reading_errors:
                print(e)


def send_db():
    print('sending Database')
    print(os.getcwd())
    msg = Mailer('Database Backup')
    msg.add_body("<html>Here is the Database Backup")
    msg.add_body("</br> It is now " + datetime.datetime.now().strftime('%A %d-%b-%Y %H:%M'))
    msg.add_body("</html>")
    msg.add_recipient('ray@rayburns.nz')
    msg.add_attachment('../instance/asc.sqlite')
    msg.send()


def send_med_bfr_to_cfi():
    mems = Pilot.query.filter(Pilot.active == True).filter(Pilot.email_med_warning == True).order_by(Pilot.surname).all()
    thatlist = Pilot.query.filter(Pilot.active == True).filter(Pilot.email_bfr_warning == True).order_by(Pilot.surname).all()
    for m in thatlist:
        if m not in mems:
            mems.append(m)
    count = 0
    email_list = [{'name': 'Name', 'medical': 'Medical', 'bfr': 'BFR', 'message': 'Message'}]
    for m in mems:
        msgs = []
        if m.email_bfr_warning:
            if m.bfr_due is not None and m.bfr_due < datetime.date.today():
                msgs.append('BFR Expired')
            elif m.bfr_due is not None and m.bfr_due < datetime.date.today() + relativedelta(days=60):
                msgs.append('BFR Coming Up')
        if m.email_med_warning:
            if m.medical_due is not None and m.medical_due < datetime.date.today():
                msgs.append('Medical Expired')
            elif m.medical_due is not None and m.medical_due < datetime.date.today() + relativedelta(days=60):
                msgs.append('Medical Coming Up')
        if len(msgs) > 0:
            count += 1
            email_list.append(
                {'Name': m.fullname, 'Medical': m.medical_due, 'BFR': m.bfr_due, 'Message': ','.join(msgs)})
    if count > 0:
        msg = Mailer('Medical and BFR Status')
        msg.add_body_list(email_list)
        msg.add_recipient('ray@rayburns.nz')
        msg.add_recipient('pbthorpe@xtra.co.nz')
        msg.add_recipient('lionelpnz@gmail.com')
        msg.send()

def send_bfr_reminders_to_members():
    mems = Pilot.query.filter(Pilot.active == True).filter(Pilot.email_bfr_warning == True).order_by(Pilot.surname).all()
    for m in mems:
        if m.email is not None and m.type != 'SOCIAL':
            if m.bfr_due is not None and m.bfr_due < datetime.date.today() + relativedelta(days=60):
                msg = Mailer('BFR Reminder')
                msg.add_body("<HTML>")
                if m.bfr_due is not None and m.bfr_due < datetime.date.today():
                    msg.add_body('Our records show that your BFR has Expired.<br>')
                    msg.add_body(f'It appears to have expired on {m.bfr_due.strftime("%B %d, %Y")}.<br>')
                else:
                    msg.add_body('Our records show that your BFR is nearly due.<br>')
                    msg.add_body(f'It appears to be due  on {m.bfr_due.strftime("%B %d, %Y")}.<br>')
                msg.add_body('You may have had this done elsewhere in which case please let the CFI know.<br>')
                msg.add_body('</html>')
                # debug:
                # msg.add_body(f'Would have been sent to {m.fullname} at {m.email}<br>')
                msg.add_recipient(m.email)
                msg.send()
                app.logger.info(f'BFR Reminder sent to {m.fullname}')

def send_medical_reminders_to_members():
    mems = Pilot.query.filter(Pilot.active == True).filter(Pilot.email_med_warning == True).order_by(Pilot.surname).all()
    for m in mems:
        if m.email is not None and m.type != 'SOCIAL':
            if m.medical_due is not None and m.medical_due < datetime.date.today() + relativedelta(days=60):
                msg = Mailer('Medical Reminder')
                msg.add_body("<HTML>")
                if m.medical_due is not None and m.medical_due < datetime.date.today():
                    msg.add_body('Our records show that your Medical has Expired<br>')
                    msg.add_body(f'It appears to have expired on {m.medical_due.strftime("%B %d, %Y")}<br>')
                else:
                    msg.add_body('Our records show that your Medical is nearly due<br>')
                    msg.add_body(f'It appears to be due  on {m.medical_due.strftime("%B %d, %Y")}<br>')
                msg.add_body('You are required to have a valid medical if you are flying passengers or students<br>')
                msg.add_body('If you are over 70 you will require a DL9 Medical which can be booked with your GP.<br>')
                msg.add_body('If you are under 70 you may choose to use either a DL9 Medical or the standard GNZ medical form')
                msg.add_body(' which can be found on the GNZ website.<br>')
                msg.add_body('</html>')
                # debug:
                # msg.add_body(f'Would have been sent to {m.fullname} at {m.email}<br>')
                msg.add_recipient(m.email)
                msg.send()
                app.logger.info(f'Medical Reminder sent to {m.fullname}')

def send_base_pass_reminders_to_members():
    mems = Pilot.query.filter(Pilot.active).order_by(Pilot.surname).all()
    for m in mems:
        if (m.email is not None and
                    m.age >= 18 and
                    (m.basepassexpirydate is None or
                    m.basepassexpirydate < datetime.date.today() - relativedelta(months=2) ) and
                    m.fullname not in ['OTHER CLUB MEMBER'] and
                    m.email_basepass_warning):
                msg = Mailer('Base Pass Reminder')
                msg.add_body("<HTML>")
                if m.basepassexpirydate is  None:
                    msg.add_body('We do not appear to have a record of your base pass.<br>')
                elif m.basepassexpirydate is not None and m.basepassexpirydate < datetime.date.today():
                    msg.add_body('Our records show that your Base Pass has expired<br>')
                    msg.add_body(f'It appears to have expired on {m.basepassexpirydate.strftime("%B %d, %Y")}<br>')
                else:
                    msg.add_body('Our records show that your Base Pass is nearly due.<br>')
                    msg.add_body(f'It appears to be due  on {m.basepassexpirydate.strftime("%B %d, %Y")}.<br>')
                msg.add_body('You are required to have a valid base pass to fly at NZWP.<br>')
                msg.add_body('<ul>In order to renew your pass you must have:')
                msg.add_body('<li>a valid MOJ clearance that is no less than 6 months old.</li>')
                msg.add_body('<li>a valid H&S certificate.</li>')
                msg.add_body('<li>a pass request form signed by the current CEO.</li>')
                msg.add_body('</ul><B> PLEASE make sure this is done <u> BEFORE</u> it expires, otherwise ')
                msg.add_body(' you will force some other member to take time from their day jobs to escort you on and off base.</b><br><br>')
                msg.add_body(f'Once renewed please login to the system and update the pass details')
                msg.add_body(f' using the profile button from the menu.<br>')
                # debug:
                # msg.add_body(f'Would have been sent to {m.fullname} at {m.email}<br>')
                msg.add_body('</html>')
                msg.add_recipient(m.email)
                msg.add_recipient('ray@rayburns.nz')
                #
                msg.send()
                app.logger.info(f'Base Pass Reminder sent to {m.fullname}')

def send_stats_to_gnz(asat):
    """
    This is the text of the email from Max...
    The usual 6-monthy flight stats are now called for.  As a reminder of what is required (criteria), please see the attachment.
        To complete your return just reply to this message with the following information:
        1.    Number of aero-tow launches
        2.    Number of winch launches
        3.    Number of automobile launches
        4.    Number of self-launches
        5.    Total number of flights by club gliders (ie not private)
        -       Number of trial flights within this total
        -       Number of youth flights (under 26 years) within this total
        Number of First Solos – please also provide the names of your first-solos so we don’t double-count them!
    :return:
    """
    # Get the first solos....
    sql = sqltext('''
    select distinct t0.flt_date, t0.pic
        from flights t0
        join aircraft t1 on t0.ac_regn  = t1.regn 
        join pilots t2 on t0.pic = t2.fullname
        where t0.linetype  = 'FL'
        and t0.flt_date > DATETIME(:asat, '-6 month')
        -- the pic can't flown as pic before this flight date
        and t0.pic not in (select s0.pic from flights s0 where s0.pic  = t0.pic and s0.flt_date < t0.flt_date)
        -- double check the A Badge rating in case it is a member that has started flying after a long break
        and t0.pic in (
        select s1.fullname from membertrans s0
        join pilots s1 on s0.memberid = s1.id
        where s0.transtype = 'RTG'
        and s0.transsubtype  = 'AB'
        and s0.transdate > DATETIME(:asat, '-6 month'))
    ''')
    solos = db.engine.execute(sql, asat=asat.strftime('%Y-%m-%d')).fetchall()
    # get the other stats
    sql = sqltext('''
    select 'Number of flights by club gliders' stat,count(*) number
        from flights t0
        join aircraft t1 on t0.ac_regn  = t1.regn 
        where linetype = 'FL'
        and owner = 'ASC'
        and flt_date > DATETIME(:asat, '-6 month')
        union
        select 'Number of Aerotow Launches', count(*)
        from flights
        where linetype = 'FL'
        and tug_regn != 'SELF LAUNCH'
        and flt_date > DATETIME(:asat, '-6 month')
        union
        select 'Number of Self Launches', count(*)
        from flights
        where linetype = 'FL'
        and tug_regn = 'SELF LAUNCH'
        and flt_date > DATETIME(:asat, '-6 month')
        union
        select 'Number of flights by ATC gliders',count(*)
        from flights t0
        join aircraft t1 on t0.ac_regn  = t1.regn 
        where linetype = 'FL'
        and owner = 'ATC'
        and flt_date > DATETIME(:asat, '-6 month')
        Union
        select 'Number of flights in club gliders by Juniors',count(*)
        from flights t0
        join aircraft t1 on t0.ac_regn  = t1.regn 
        join pilots pic on pic.fullname = t0.pic 
        left outer join pilots p2 on p2.fullname = t0.p2
        where linetype = 'FL'
        and owner = 'ASC'
        and flt_date > DATETIME(:asat, '-6 month')
        and (strftime('%Y',:asat) -  strftime('%Y',pic.dob) < 26
        or strftime('%Y',:asat) -  strftime('%Y',p2.dob) < 26)
        UNION 
        select 'Number of Trial Flights',count(*)
        from flights t0
        join aircraft t1 on t0.ac_regn  = t1.regn 
        where linetype = 'FL'
        and owner = 'ASC'
        and flt_date > DATETIME(:asat, '-6 month')
        and ( upper(t0.payer) = 'TRIAL FLIGHT'
        or upper(t0.p2) like '%RIAL%')
    ''')
    stats = db.engine.execute(sql, asat=asat.strftime('%Y-%m-%d')).fetchall()
    # now email it
    msg = Mailer('Statistics')
    msg.add_body('<html>For the period {} to {} <br>'.format(asat - relativedelta(months=6), asat))
    msg.add_body('<br>Here are the first solos<br>')
    # row one has to be titles
    msgdict = [x._asdict() for x in solos]
    msgdict.insert(0, ['Date of First Solo', 'Name'])
    msg.add_body_list(msgdict)
    msg.add_body('<br>')
    msg.add_body('Here are the other statistics')
    msgdict = [x._asdict() for x in stats]
    msgdict.insert(0, ['Statistic', 'Count'])
    msg.add_body_list(msgdict)
    msg.add_body('No winch Launching or Automobile Launches</html>')

    msg.add_recipient('ray@rayburns.nz')
    msg.add_recipient('max.stevens@scorch.co.nz')
    msg.send()
    app.logger.info(f'Statistics email sent to Max.')


def getpilot(somename):
    names = somename.split(' ')
    if names[1] is not None:
        # print(names[1])
        thispilot = Pilot.query.filter(Pilot.member).filter(Pilot.active).filter(
            Pilot.fullname.ilike('%' + names[1] + '%')).first()
        if not thispilot:
            log.error('failed to find person {}'.format(somename))
            return None
        else:
            # print('{} found'.format(thispilot.email))
            return thispilot


def send_roster_email(thisdate, dayevents, instructor, tp, dp):
    """
    :param thisdate: The date in question.  Only sends one mail per date
    :param events: a list of calendar event objects provided by ics module
    :param instructor: A Pilot object for the instructor
    :param tp: A Pilot object for the tow pilot
    :param dp: A Pilot object for the duty Pilot
    :return: None
    """
    log.info('Event email being sent to {}'.format(instructor.fullname))
    msg = Mailer('Events for this coming weekend')
    msg.add_body('<html>')
    msg.add_body('Events for {}'.format(thisdate.strftime('%A, %d %B')))
    msg.add_body('<br>')
    if instructor is None:
        print('Date with no instructor {}'.format(thisdate))
    else:
        # msg.add_body('Should have been emailed to {}'.format(instructor.email))
        msg.add_body('<br>')
        msg.add_body('Instructor is {}'.format(instructor.fullname))
        msg.add_body('<br>')
        if tp:
            msg.add_body('Tow Pilot is {}'.format(tp.fullname))
            msg.add_body('<br>')
        if dp:
            msg.add_body('Duty Pilot is {}'.format(dp.fullname))
            msg.add_body('<br>')
        msg.add_body('<br>')
        if len(dayevents) > 0:
            msg.add_body('<B>Events to be aware of:</B>')
            msg.add_body('<br>')
            for de in dayevents:
                msg.add_body(de.name)
                msg.add_body('<br>')
            msg.add_body('<br>')
            msg.add_body('Please check the club calendar for extra details including contact numbers.')
            msg.add_body('You will need to contact affected individuals or groups if flying is cancelled for any reason.')
            msg.add_body('<br>')
        msg.add_body('<br>')
        msg.add_recipient(instructor.email)
        msg.add_recipient(tp.email)
        msg.add_recipient('ray@rayburns.nz')
        msg.add_body('</html>')
        msg.send()
    if dp is not None:
        msg = Mailer('Duty Pilot reminder')
        msg.add_body('<html>')
        msg.add_body('This is a reminder that you are duty pilot this weekend.')
        msg.add_body('<br>')
        msg.add_body('The duty pilot is a critical role for the smoothing running of club operations.')
        msg.add_body('Your main role is to ensure the ground operations run smoothly.')
        msg.add_body('That does not mean that you have to do everything, just ensure that someone is doing all the tasks.')
        msg.add_body('In particular:')
        msg.add_body('<ul>')
        msg.add_body('<li>Ensure flights and payments are correctly recorded.</li>')
        msg.add_body('<li>Ensure a wing runner is available for each launch. </li>')
        msg.add_body('<li>Ensure visitors are correctly recorded on the log sheet. </li>')
        msg.add_body('<li>Ensure trial flights have completed an indemnity form. </li>')
        msg.add_body('</ul')
        msg.add_body('<br>')
        msg.add_body('If you cannot make your duty please organise a replacement. ')
        msg.add_body('<B>Do not contact either the CFI or Warm Air expecting them to sort it out.</B> ')
        msg.add_body('This is your responsibility.')
        msg.add_body(f'TEST MODE: Mail would have been sent to {dp.fullname} at {dp.email}.')
        msg.add_body('</html>')
        msg.add_recipient('ray@rayburns.nz')
        msg.send()
        app.logger.info(f'Duty Pilot Reminder (TEST MODE) sent to {dp.fullname}')


def send_summary_event_email(events):
    """
    This routine sends a summary of events and contact details.  It is mainly intended
    for base operations (akbaseoperatons@nzdf.mil.nz) and the tower (WP_Tower@airways.co.nz)
    :param events: a list of calendar event objects provided by ics module
    :return: None
    """
    msg = Mailer('Upcoming Gliding Club Events and Contacts ')
    msg.add_body('<html>')
    msg.add_body('<b> Upcoming Events </b>')
    # Create a list of dictionaries for the events
    eventlist=[{'Date':'', 'Description':''}]  # title row
    for event in events:
        thismatch = re.search("(^INS:)(.*)(TP:)(.*)(DP:)(.*)", event.name)
        eventname = event.name
        if thismatch:
            thisinstr = getpilot(thismatch.group(2))
            log.info(f'Found Instructor for day: {thisinstr.fullname}')
            thistp = getpilot(thismatch.group(4))
            eventname = f"Instructor : {thisinstr.fullname} ({thisinstr.mobile}), Tow Pilot : {thistp.fullname} ({thistp.mobile})"
        else:
            thismatch = re.search("(^GNW:)", event.name)
            if thismatch:
                eventname = f"ATC Cadets : {event.name} "
            else:
                thismatch = re.search("(^Trial Flight)", event.name)
                if thismatch:
                    eventname = None # don't include this one
        if eventname is not None:
            print(f'Adding event: {eventname}')
            eventlist.append({'Date': event.begin.to('local').datetime.strftime('%A, %d %B'), 'Name': eventname})
    msg.add_body_list(eventlist)

    # create a list of dictionaries for use in the smtp mailer function....
    instructors = db.session.query(Pilot.fullname,Pilot.mobile).filter(Pilot.active).filter(Pilot.instructor).all()
    dictlist = [x._asdict() for x in instructors]
    dictlist.insert(0, ['Name', 'Mobile'])
    msg.add_body('<br>')
    msg.add_body('<hr>')
    msg.add_body('<b> Full List of Current Instructors </b>')
    msg.add_body_list(dictlist)

    #CFI
    cfi_user = db.session.execute(select(UserRoles).join(UserRoles.role_rec).filter(Role.name == 'CFI')).one_or_none()
    if cfi_user is not None:
        print(cfi_user[0].user_rec.pilot_tbl.fullname)
        msg.add_body('<br>')
        msg.add_body('<hr>')
        msg.add_body(f'<b> CFI:  {cfi_user[0].user_rec.pilot_tbl.fullname} ({cfi_user[0].user_rec.pilot_tbl.mobile}) {cfi_user[0].user_rec.pilot_tbl.email} or cfi@ascgliding.org   </b>')

    msg.add_body('</html>')

    # send the mail
    recipient = db.session.query(Slot.slot_data).filter(Slot.slot_type == 'SYSTEM').filter(Slot.slot_key == 'SUMMARYEVENTEMAIL').one_or_none()
    print(recipient[0])
    if recipient is not None:
        for r in recipient[0].split(','):
            log.info('Event summary email being sent to {}'.format(r))
            msg.add_recipient(r)
    # msg.add_recipient(sendto)
    msg.send()

def update_roster(rdate, instr, tp, dp):
    """
    Update the roster table from the calendar
    :param date: The day in question
    :param instr: A pilot object for the instructor
    :param tp: A pilot object for the towie
    :param dp: A pilot object for the duty pilot
    :return:
    """
    thisroster = Roster.query.filter(Roster.roster_date == rdate).first()
    try:
        if not thisroster:
            newroster = Roster(roster_date=rdate)
            if instr is not None:
                newroster.roster_inst=instr.fullname
            if tp is not None:
                newroster.roster_tp=tp.fullname
            if dp is not None:
                newroster.roster_dp=dp.fullname
            db.session.add(newroster)
        else:
            if instr is not None:
                thisroster.roster_inst = instr.fullname
            if tp is not None:
                thisroster.roster_tp = tp.fullname
            if dp is not None:
                thisroster.roster_dp = dp.fullname
        db.session.commit()
    except Exception as e:
        log.error('Failed to Add new row to roster:{}'.format(str(e)))


def geteventlist(file, startdate, enddate,prefix=None):
    if file.startswith('http'):
        icsfile = requests.get(file).text
        thiscal = Calendar(icsfile)
    else:
        with open(file, "r") as f:
            thiscal = Calendar(f.read())
    if thiscal is None:
        return []
    rtnlist = []
    for e in thiscal.timeline.included(arrow.get(startdate), arrow.get(enddate)):
        if prefix is not None:
            e.name = prefix + e.name
        log.info("added {} to eventlist".format(e.name))
        rtnlist.append(e)
    return rtnlist


def eventlist(startdate, enddate):
    """
    This function uses the ics.py package to return a list of events
    printing a single event will look very much like an ics file:
        BEGIN:VEVENT
        CREATED:20250913T014049Z
        DTSTART;VALUE=DATE:20251108
        DTEND;VALUE=DATE:20251109
        DTSTAMP:20251108T172829Z
        LAST-MODIFIED:20251015T055601Z
        SUMMARY:INS:I BURR TP:R Burns DP:D MCGOWAN
        END:VEVENT
    But note that the data in each event is referred to via something
    like event.begin or event.description.

    Be careful when dealing with event dates.  These are represented in the
    ics package as arrow objects.  So you need to review the documentation
    for that object to understand how to deal with them.

    :param startdate:
    :param enddate:
    :return: a list of event objects as defined in the ics.py module
    """

    # print(icalendar.__version__)

    print('processing roster between {} and {}'.format(startdate, enddate))
    log.info('processing roster between {} and {}'.format(startdate, enddate))

    # ray - private
    myurl = "https://calendar.google.com/calendar/ical/kc802pkua73iejv9oho665ae0k%40group.calendar.google.com/private-28220b1eeb53d8a34830f66b4ae92040/basic.ics"
    # asc - public calendar format
    ascurl = "https://calendar.google.com/calendar/ical/ascgliding%40gmail.com/public/basic.ics"
    # Atc
    atcurl = "https://calendar.google.com/calendar/ical/pegasus.flying.trust%40gmail.com/public/basic.ics"

    # This works fine:
    # with urlopen(myurl) as calendar:
    #     for line in calendar:
    #         print(line.decode('iso-8859-1'))

    # using icalendar
    # This is what we want live:
    # icsfile = requests.get(myurl).text
    # thiscal = Calendar(icsfile)
    # for testing:
    # with open("instance/basic.ics","r") as f:
    #     thiscal = Calendar(f.read())
    # lastdate = None
    # dayevents = []
    # There may be some events in the calendar that are not related to the roster
    # such as committee meetings and so on.  We don't want to process those
    # date_has_roster = False
    # eventlist = geteventlist("../instance/basic.ics", startdate,enddate)
    # eventlist.extend(geteventlist("../instance/atc.ics", startdate,enddate, "GNW:"))
    eventlist = geteventlist(ascurl, startdate,enddate)
    eventlist.extend(geteventlist(atcurl, startdate,enddate, "GNW:"))
    # need to ensure everything is date order after appending the ATC items
    eventlist.sort(key=lambda x: x.begin)
    # print('Herer are all the events')
    # for e in eventlist:
    #     print("{} : {}".format(e.begin.to('local'), e.name))
    return eventlist

def clubemails(events):
    lastdate = None
    dayevents = []
    date_has_roster = False
    for event in events:  # thiscal.timeline.included(arrow.get(startdate),arrow.get(enddate)):
        log.info('Processing {} on {}'.format(event.name, event.begin.to('local').date()))
        # build a  list of all items on this date....
        if lastdate is None or event.begin.to('local').date() != lastdate:
            if date_has_roster: # and len(dayevents) != 0:
                send_roster_email(lastdate, dayevents, thisinstr, thistp, thisdp)
                # send_base_ops_email(lastdate, dayevents, thisinstr, thistp, thisdp)
            # now get ready for the next day
            dayevents = []
            thisinstr = None
            date_has_roster = False
        # look for the duty items but don't add that to the day events
        thismatch = re.search("(^INS:)(.*)(TP:)(.*)(DP:)(.*)", event.name)
        if thismatch:
            # print(event.begin.to('local'), event.name, thismatch.group(2))
            # print(event.name)
            # print(thismatch.group(2))
            # print(thismatch.group(4))
            thisinstr = getpilot(thismatch.group(2))
            log.info(f'Found Instructor for day: {thisinstr.fullname}')
            thistp = getpilot(thismatch.group(4))
            try:
                thisdp = getpilot(thismatch.group(6))
            except Exception as e:
                if str(e) == 'list index out of range':
                    # The duty pilot may not be defined (esp in the xmas hols)
                    thisdp = None
            date_has_roster = True
            update_roster(event.begin.to('local').date(), thisinstr, thistp, thisdp)
        else:
            # it's not the duty event so add it to theseevents.
            dayevents.append(event)
        lastdate = event.begin.to('local').date()
    # End of loop - do last record
    # if len(dayevents) != 0 and date_has_roster:
    if date_has_roster:
        # here is what we do with it.
        # print("emailed")
        send_roster_email(lastdate, dayevents, thisinstr, thistp, thisdp)
        # send_base_ops_email(lastdate, dayevents, thisinstr, thistp, thisdp)



def get_metforecast(long,lat):
    apikey = Slot.query.filter(Slot.slot_type == 'SYSTEM').filter(Slot.slot_key == 'METSERVICEAPIKEY').first()
    thiswx = MetService()
    if apikey is not None:
        # thiswx.ApiKey="EkwAkjmmhG58Ur6Tu1ntjU"
        thiswx.ApiKey = apikey.slot_data
    wxfile = '../instance/wx.json'
    thiswx.get_current(long, lat, savefilename=wxfile, reading_count=12)


if __name__ == '__main__':
    with app.app_context():
        # The execution time is 0400.
        # we use sys.platform to ensure that we don't leave debugs in live code.
        # sys.platform returns 'win32' on windows and 'linux' that pythonanywhere
        if sys.platform == 'win32':
            try:
                if 'MAIL_DEBUGX' in app.config:
                    log.info("checkiung I don't get this")
                log.info("But I do get this")
            #     log.info("Dayend started")
                print("starting in test")
                # log.info("Updating Readings")
                # update_auto_readings()
                send_base_pass_reminders_to_members()
                exit()
                # testmailer()
                # send_med_bfr_to_cfi()
                # exit()
                # print("finished med and bfr")
                # sdate = datetime.date(2024,10,11)
                # edate = sdate + relativedelta(days=7)
                # processcalendar(sdate, edate)
                # send_bfr_reminders_to_members()
                # send_medical_reminders_to_members()
                # exit()
                # get_metforecast(174.6131,-36.7928)
                # log.info("Updating Readings")
                # update_auto_readings()
                # exit()
                sdate = datetime.date(2026,1,9)
                edate = sdate + relativedelta(days=7)
                events = eventlist(sdate, edate)
                clubemails(events)

            except Exception as e:
                print(f'**** an error occured: {str(e)}')

            msg = Mailer('The Dayend is in debug mode')
            msg.add_body('<html>is that right?</html>')
            msg.add_recipient('ray@rayburns.nz')
            msg.send()

            exit()

        # will never run on windows.....
        if sys.platform == 'linux':  # For pythonanywhere
            try:
                # ---------------------------------------------------------------------------------------------------
                # send me the database on Saturdays and Sundays.
                if datetime.datetime.today().weekday() in [6, 0]:
                    log.info("Database Emailed during Dayend")
                    send_db()

                # Upload the calendar
                if datetime.date.today().weekday() in [4]:  # Fridays.
                    sdate = datetime.date.today()
                    edate = sdate + relativedelta(days=7)
                    log.info("Sending Calendar Event Emails")
                    events = eventlist(sdate, edate)
                    clubemails(events)
                    send_summary_event_email(events)

                # Send statistics on the first of the month
                if datetime.date.today().day == 1 and (datetime.date.today().month == 1 or datetime.date.today().month == 7):
                    log.info("Sending Statistic Emails")
                    send_stats_to_gnz(datetime.date.today() - relativedelta(days=1))

                # Update maintenance readings
                log.info("Updating Readings")
                update_auto_readings()

                # Maintenance emails
                if datetime.date.today().weekday() in [0]:  # 0 is Monday
                    log.info("Sending Maintenance Emails")
                    send_maintenance_emails()

                # medicals and BFR to members
                if datetime.date.today().weekday() in [1]:  # 1 is Tuesday ... just to balance the number of emails.
                    log.info("Sending Medical and BFR Emails to Members")
                    send_bfr_reminders_to_members()
                    send_medical_reminders_to_members()

                # Base Pass remindders
                if datetime.date.today().weekday() in [2]:  # 1 is Wednesday ... just to balance the number of emails.
                    log.info("Sending Base Pass Emails")
                    send_base_pass_reminders_to_members()

                # send Peter, Lionel and me medical and BFR data on Friday Mornings.
                if datetime.datetime.today().weekday() in [4]:
                    log.info("Sending Medical and BFR Summary details to CFIs")
                    send_med_bfr_to_cfi()

                print("Dayend completed successfully")

            except Exception as e:
                print(f'**** DAYEND: an error occured: {str(e)}')
                msg = Mailer('A Problem occurred with the Flying Club Dayend')
                msg.add_body('<html>The following error occurred:')
                msg.add_body(f'<br>{str(e)}<br>')
                msg.add_recipient('ray@rayburns.nz')
                msg.send()
