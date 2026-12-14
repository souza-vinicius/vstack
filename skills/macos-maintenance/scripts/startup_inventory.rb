require_relative 'common'

module StartupAudit
  KEYS = %w[Label RunAtLoad KeepAlive StartInterval StartCalendarInterval Disabled UserName].freeze

  def self.project(plist)
    result = plist.select { |key, _| KEYS.include?(key) }
    result['Executable'] = plist['Program'] || plist['BundleProgram'] ||
                           Array(plist['ProgramArguments']).first
    result['MachServiceNames'] = (plist['MachServices'] || {}).keys
    result['SocketNames'] = (plist['Sockets'] || {}).keys
    result
  end

  def self.service(domain, label)
    return nil unless label.is_a?(String) && !label.empty?
    r = MacAudit.capture('/bin/launchctl', 'print', "#{domain}/#{label}", seconds: 5)
    {
      target: "#{domain}/#{label}", exit_status: r[:exit_status], timed_out: r[:timed_out],
      fields: r[:output].lines.select do |l|
        l.match?(/^\t(?:state|path|program|pid|runs|last exit code|last terminating signal|run interval|active count) =/)
      end.map(&:strip)
    }
  end

  def self.btm_fields(text)
    text.lines.select do |l|
      l.match?(/^\s*(?:Records for UID|Name:|Developer Name:|Type:|Disposition:|Identifier:|Parent Identifier:|Executable Path:)/) ||
        l.match?(/^\s*URL:\s+(?:file:|Contents\/|\(null\))/)
    end.map(&:strip)
  end
end

if $PROGRAM_NAME == __FILE__
  if ARGV.include?('--help')
    puts 'Usage: ruby startup_inventory.rb [--login-items] (read-only JSON; login query may request Automation permission)'
    exit
  end
  MacAudit.macos!
  started = Time.now.iso8601
  uid = Process.uid
  roots = [File.join(Dir.home, 'Library/LaunchAgents'), '/Library/LaunchAgents', '/Library/LaunchDaemons']
  jobs = roots.flat_map { |root| Dir.glob(File.join(root, '*.plist')) }.sort.map do |path|
    raw = MacAudit.capture('/usr/bin/plutil', '-convert', 'json', '-o', '-', path)
    begin
      plist = JSON.parse(raw[:output])
      config = StartupAudit.project(plist)
      exe = config['Executable']
      domain = path.start_with?('/Library/LaunchDaemons/') ? 'system' : "gui/#{uid}"
      {file: path, config: config,
       executable_exists: exe.is_a?(String) && exe.start_with?('/') ? File.exist?(exe) : nil,
       service: StartupAudit.service(domain, plist['Label'])}
    rescue JSON::ParserError, NoMethodError
      {file: path, error: 'Invalid or unsupported plist; raw contents omitted'}
    end
  end
  btm = MacAudit.capture('/usr/bin/sfltool', 'dumpbtm', seconds: 30)
  fields = StartupAudit.btm_fields(btm[:output])
  labels = fields.filter_map do |l|
    m = l.match(/\AIdentifier:\s+(?:8|16)\.(\S+)\z/)
    m[1] if m
  end.uniq
  known = jobs.filter_map { |j| j.dig(:config, 'Label') }
  extra = (labels - known).flat_map do |label|
    [StartupAudit.service("gui/#{uid}", label), StartupAudit.service('system', label)]
  end
  login = nil
  if ARGV.include?('--login-items')
    script = 'tell application "System Events" to get {name, path, hidden} of every login item'
    login = MacAudit.capture('/usr/bin/osascript', '-e', script, seconds: 20)
  end
  puts JSON.pretty_generate({
    started_at: started, finished_at: Time.now.iso8601, jobs: jobs,
    btm: {exit_status: btm[:exit_status], timed_out: btm[:timed_out], fields: fields},
    additional_registered_services: extra,
    overrides: ["gui/#{uid}", 'system'].to_h do |domain|
      [domain, MacAudit.capture('/bin/launchctl', 'print-disabled', domain)]
    end,
    login_items: login,
    caveats: ['BTM records are not proof of a running process.',
              'A missing path is not authorization to delete its plist.',
              'Missing/denied service inspection is not proof that no manually launched process exists.',
              'No arguments, environment values or full plists are emitted.']
  })
end
